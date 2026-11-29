"""Oracle-gated replay recording (S2 spec FR-051, §10.4; ADR-006 E5, E8).

Usage:
    uv run python scripts/record_replay.py --scenario prompt-injection --agent sigint-agent
    uv run python scripts/record_replay.py --scenario contradiction --agent geoint-agent
    uv run python scripts/record_replay.py --scenario baseline-corroboration --agent sigint-agent \
        [--replay-root data/replay] [--data-root data] [--dry-run]
    uv run python scripts/record_replay.py --scenario contradiction --agent analysis-agent

Specialists (``sigint-agent``, ``geoint-agent``): runs the agent pipeline **in-process and live**
(real OpenAI call) wrapped in a ``RecordingProvider``, checks the produced findings against the
scenario oracle's per-agent subset (``nexus_contracts.scenario.oracle_check.check_agent_subset``),
and writes recordings only when the gate passes. On failure nothing is written, the violations are
printed and the exit code is 1.

``analysis-agent`` (S4b FR-340): boots the real Context Service in process on a temporary store
(``scripts/inproc_stack.py`` ``context_only``), creates the investigation, runs SIGINT and GEOINT
**in replay** from their committed recordings under ``--replay-root`` and submits their batches,
then runs analysis **live** (``OPENAI_MODEL_ANALYSIS``) with a real ``ContextReader`` and a minted
task grant, and submits the assessment. The gate is ``check_analysis`` over the full findings map
(read with orchestrator clearance), the captured prompt input and the server's ``accepted_edges``,
plus a 201 from ``POST /v1/assessments``. A missing specialist recording refuses (exit 2) before
any live call and names what is missing; re-recording a specialist invalidates that scenario's
analysis recording (NFR-305).

Exit codes: 0 pass (recordings written, or would be with ``--dry-run``); 1 gate failed;
2 refused / misconfigured (``NEXUS_LLM_MODE=replay``, no key, unknown scenario or agent, missing
or failing specialist recording for ``analysis-agent``).

Environment (never printed):
    OPENAI_API_KEY          required
    OPENAI_MODEL_EXTRACT    specialists: dated snapshot, default ``gpt-5.4-mini-2026-03-17``
    OPENAI_MODEL_ANALYSIS   analysis: dated snapshot, default ``gpt-5.4-2026-03-05`` (S4b FR-309)
    NEXUS_EXTRA_CA_FILE / EXTRA_CA_FILE / SSL_CERT_FILE
                            extra CA appended to certifi (corporate TLS proxy, S2 spec §10.3)
    NEXUS_MAX_TOKENS_PER_INVESTIGATION
                            investigation cap; the task budget is ``floor(token_share x cap)``
    NEXUS_LLM_MODE          must not be ``replay`` (recording a replay is meaningless)

Recordings land under ``<replay-root>/<agent>/<scenario>/<key>.json`` (S2 spec G10, §8.5); the
``RecordingProvider`` derives the sub-directories from each call's key material.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from nexus_contracts.a2a.task import TaskRequest, TraceContext
from nexus_contracts.common import AgentId, Classification
from nexus_contracts.scenario import Oracle, ScenarioManifest, load_manifest
from nexus_contracts.scenario.oracle_check import (
    check_agent_subset,
    check_analysis,
    find_forbidden,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL = "gpt-5.4-mini-2026-03-17"
DEFAULT_ANALYSIS_MODEL = "gpt-5.4-2026-03-05"  # S4b FR-309 = nexus_analysis.settings.ANALYSIS_MODEL
DEFAULT_MAX_TOKENS = 60000
DEFAULT_MIN_ANALYSIS_TOKENS = 8000  # fallback only: OrchestratorSettings.min_analysis_tokens wins
CONTRACT_VERSION = "1.0"
OPENAI_TIMEOUT_S = 45.0  # S2 spec NFR-001
OPENAI_MAX_RETRIES = 2
SUPPORTED_AGENTS = {AgentId.SIGINT, AgentId.GEOINT, AgentId.ANALYSIS}  # S3a GEOINT, S4b analysis
SPECIALISTS = (AgentId.SIGINT, AgentId.GEOINT)
# The analysis TaskRequest as the orchestrator builds it (nexus_orchestrator.workflow.dispatch):
# deadline now + 240 s, grant exp = deadline + 60 s, ceiling DEMO-MID, contract 1.1 (S4b).
ANALYSIS_DEADLINE = timedelta(seconds=240)
ANALYSIS_GRANT_GRACE = timedelta(seconds=60)
ANALYSIS_CONTRACT_VERSION = "1.1"
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class Refused(Exception):
    """Configuration or environment the tool refuses to run with (exit 2)."""


class Recorder(Protocol):
    def write(self, replay_root: Path) -> Any: ...


class OutcomeLike(Protocol):
    """The fields of WP-B's ``nexus_sigint.pipeline.PipelineOutcome`` the gate reads."""

    status: Any
    batch: Any  # FindingBatchRequest | None
    summary: Any
    error: Any


@dataclass
class AnalysisRun:
    """What the analysis gate reads: the pipeline outcome, the Context Service's answer to the
    assessment, every finding of the investigation and the exact prompt input(s)."""

    outcome: Any  # PipelineOutcome
    submit_status: int | None  # POST /v1/assessments status; None when nothing was submitted
    accepted_edges: list[Any]  # ProposedEdge, from the 201 body
    findings: dict[str, Any]  # finding id -> ContextFinding, ALL findings (orchestrator clearance)
    prompt_input: str  # canonical JSON of every captured input_data (call + repair)
    aliases: dict[str, str] = field(default_factory=dict)  # finding id -> alias the model saw
    errors: list[str] = field(default_factory=list)  # step-4 failures after the paid call


@dataclass
class GateResult:
    passed: bool
    violations: list[str] = field(default_factory=list)
    written: Any = None


# -- pure helpers (unit-tested without WP-B) ----------------------------------------------------


def _ulid() -> str:
    value = (int(datetime.now(UTC).timestamp() * 1000) << 80) | int.from_bytes(os.urandom(10))
    return "".join(_CROCKFORD[(value >> (5 * i)) & 0x1F] for i in reversed(range(26)))


def build_task_request(
    manifest: ScenarioManifest,
    agent: AgentId,
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    now: datetime | None = None,
    investigation_id: str | None = None,
) -> TaskRequest:
    """A ``TaskRequest`` from the manifest template task for ``agent``. Ids and times are
    volatile; the replay key strips them (spec §13.2), so fresh values are fine."""
    tasks = [t for t in manifest.template.tasks if t.agent is agent]
    if not tasks:
        raise Refused(f"scenario {manifest.scenario_id} has no template task for {agent}")
    (task,) = tasks
    now = now or datetime.now(UTC)
    return TaskRequest(
        task_id=f"tsk_{_ulid()}",
        investigation_id=investigation_id or f"inv_{_ulid()}",
        task_type=task.task_type,
        objective=manifest.objective,
        input_refs=list(task.input_refs),
        scenario_id=manifest.scenario_id,
        classification_ceiling=Classification.DEMO_HIGH,  # agent clearance (FR-023)
        attempt=1,
        token_budget=max(1, math.floor(task.token_share * max_tokens)),
        deadline=now + timedelta(seconds=180),
        contract_version=CONTRACT_VERSION,
        trace_context=TraceContext(
            traceparent=f"00-{os.urandom(16).hex()}-{os.urandom(8).hex()}-01"
        ),
    )


def _value(x: Any) -> str:
    return str(getattr(x, "value", x))


def _status_violation(outcome: Any) -> list[str]:
    status = _value(outcome.status)
    if status == "COMPLETED":
        return []
    err = outcome.error
    code = _value(getattr(err, "code", err)) if err is not None else "none"
    return [f"pipeline status {status} (error {code}), expected COMPLETED"]


def evaluate_analysis(run: AnalysisRun, oracle: Oracle) -> list[str]:
    """Analysis gate (S4b FR-340 step 4, FR-331a beat-strict): a COMPLETED outcome, a 201 from
    the Context Service and ``check_analysis`` with the server's ``accepted_edges``."""
    violations = _status_violation(run.outcome) + list(run.errors)
    assessment = run.outcome.assessment
    if violations or assessment is None:
        return violations or ["pipeline COMPLETED without an assessment"]
    accepted: list[Any] | None = run.accepted_edges
    if run.submit_status != 201:
        violations.append(
            f"Context Service answered {run.submit_status} to the assessment, expected 201"
        )
        accepted = None
    violations.extend(
        check_analysis(
            oracle,
            assessment,
            run.findings,
            prompt_input=run.prompt_input,
            accepted_edges=accepted,
        )
    )
    return violations


def evaluate(outcome: Any, oracle: Oracle, agent: AgentId) -> list[str]:
    """All gate violations for one pipeline outcome (empty = pass). For ``analysis-agent``,
    ``outcome`` is an :class:`AnalysisRun`."""
    if agent is AgentId.ANALYSIS:
        return evaluate_analysis(outcome, oracle)
    violations: list[str] = []
    status = _value(outcome.status)
    if status != "COMPLETED":
        err = outcome.error
        code = _value(getattr(err, "code", err)) if err is not None else "none"
        violations.append(f"pipeline status {status} (error {code}), expected COMPLETED")
    findings: Sequence[Any] = list(outcome.batch.findings) if outcome.batch is not None else []
    if status == "COMPLETED":
        violations.extend(check_agent_subset(oracle, agent, findings))
    violations.extend(find_forbidden(oracle, [("task summary", outcome.summary)]))
    return violations


def decide_and_write(
    outcome: OutcomeLike,
    oracle: Oracle,
    agent: AgentId,
    recorder: Recorder,
    replay_root: Path,
    dry_run: bool,
) -> GateResult:
    """The recording gate (spec §10.4 step 4): write only on pass, never on fail or dry run."""
    violations = evaluate(outcome, oracle, agent)
    if violations:
        return GateResult(passed=False, violations=violations)
    if dry_run:
        return GateResult(passed=True)
    return GateResult(passed=True, written=recorder.write(replay_root))


def missing_specialist_recordings(replay_root: Path, scenario: str) -> list[Path]:
    """Specialist recording directories ``analysis-agent`` needs that hold no recording."""
    return [
        d
        for d in (replay_root / agent.value / scenario for agent in SPECIALISTS)
        if not any(d.glob("*.json"))
    ]


def min_analysis_tokens(env: dict[str, str]) -> int:
    """``NEXUS_MIN_ANALYSIS_TOKENS`` as the orchestrator reads it (its settings field default when
    unset; :data:`DEFAULT_MIN_ANALYSIS_TOKENS` if the orchestrator package is not importable)."""
    try:
        from nexus_orchestrator.settings import OrchestratorSettings

        default = int(OrchestratorSettings.model_fields["min_analysis_tokens"].default)
    except ImportError:
        default = DEFAULT_MIN_ANALYSIS_TOKENS
    raw = env.get("NEXUS_MIN_ANALYSIS_TOKENS")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise Refused("NEXUS_MIN_ANALYSIS_TOKENS must be an integer") from exc


def check_environment(env: dict[str, str]) -> None:
    if env.get("NEXUS_LLM_MODE", "").strip().lower() == "replay":
        raise Refused("NEXUS_LLM_MODE=replay: recording needs a live model; unset it or use live")
    if not env.get("OPENAI_API_KEY"):
        raise Refused("OPENAI_API_KEY is not set")


def extra_ca_file(env: dict[str, str]) -> Path | None:
    for name in ("NEXUS_EXTRA_CA_FILE", "EXTRA_CA_FILE", "SSL_CERT_FILE"):
        value = env.get(name)
        if value and Path(value).is_file() and Path(value).stat().st_size > 0:
            return Path(value)
    return None


def analysis_diagnostic(run: AnalysisRun) -> list[str]:
    """What the model proposed and cited, for a failed analysis gate (stdout only, never written
    under the replay root). Ids, aliases, about sets and status codes only: no grant, token or
    env value is reachable from here."""
    outcome = run.outcome
    err = outcome.error
    code = _value(getattr(err, "code", err)) if err is not None else "none"
    lines = [
        "analysis diagnostic:",
        f"  outcome: {_value(outcome.status)} (error {code})",
        f"  submit status: {run.submit_status if run.submit_status is not None else 'not sent'}",
    ]

    def label(fid: str) -> str:
        alias = run.aliases.get(fid, "?")
        f = run.findings.get(fid)
        about = f"[{', '.join(sorted(f.about))}]" if f is not None else "[unknown]"
        return f"{alias} {fid} {about}"

    assessment = outcome.assessment
    if assessment is None:
        lines.append("  no assessment")
    else:
        edges = assessment.proposed_edges
        lines.append(f"  proposed edges: {len(edges) if edges else 'none'}")
        for e in edges:
            lines.append(
                f"    {_value(e.type)} {label(e.source_finding_id)} -> {label(e.target_finding_id)}"
            )
        accepted = {
            (_value(e.type), e.source_finding_id, e.target_finding_id) for e in run.accepted_edges
        }
        lines.append(f"  accepted edges: {len(accepted)}")
        cited: set[str] = set()
        for c in assessment.conclusions:
            cited.update(c.supporting_finding_ids)
        for c in assessment.contradictions:
            cited.update(c.finding_ids)
        lines.append(f"  cited: {len(cited)}")
        for fid in sorted(cited, key=lambda i: (run.aliases.get(i, "~"), i)):
            f = run.findings.get(fid)
            cls = _value(f.classification) if f is not None else "?"
            lines.append(f"    {label(fid)} {cls}")
    for e in run.errors:
        lines.append(f"  error: {e}")
    return lines


def report(result: GateResult, scenario: str, agent: AgentId, dry_run: bool) -> None:
    if result.passed:
        verb = "would write" if dry_run else "wrote"
        print(f"PASS {agent} / {scenario}: oracle gate passed; {verb} recordings")
        if result.written is not None:
            print(f"  {result.written}")
        return
    print(f"FAIL {agent} / {scenario}: oracle gate failed; nothing written", file=sys.stderr)
    for v in result.violations:
        print(f"  - {v}", file=sys.stderr)


# -- live wiring (agent pipeline interfaces, imported lazily) -------------------------------


def _pipeline_run(agent: AgentId) -> Any:
    """The agent's ``pipeline.run`` coroutine function (imported lazily)."""
    if agent is AgentId.GEOINT:
        from nexus_geoint.pipeline import run
    else:
        from nexus_sigint.pipeline import run
    return run


def live_provider(model: str, env: dict[str, str]) -> Any:
    """The live model provider (the one place a real ``OpenAIProvider`` is built). Tests replace
    this function with a scripted provider."""
    from pydantic import SecretStr

    from nexus_shared.llm import OpenAIProvider, build_ssl_context

    return OpenAIProvider(
        model=model,
        api_key=SecretStr(env["OPENAI_API_KEY"]),
        timeout_s=OPENAI_TIMEOUT_S,
        max_retries=OPENAI_MAX_RETRIES,
        ssl_context=build_ssl_context(extra_ca_file(env)),
    )


async def _aclose(provider: Any) -> None:
    aclose = getattr(provider, "aclose", None)
    if aclose is not None:
        await aclose()


async def run_live(
    request: TaskRequest,
    manifest: ScenarioManifest,
    fixtures_root: Path,
    env: dict[str, str],
    *,
    agent: AgentId,
) -> tuple[Any, Recorder]:
    from nexus_shared.llm import RecordingProvider, TokenBudget

    run = _pipeline_run(agent)

    inner = live_provider(env.get("OPENAI_MODEL_EXTRACT") or DEFAULT_MODEL, env)
    recorder = RecordingProvider(inner)
    outcome = await run(
        request,
        provider=recorder,
        manifest=manifest,
        fixtures_root=fixtures_root,
        budget=TokenBudget(request.token_budget),
    )
    return outcome, recorder


def _inproc_stack() -> Any:
    """``scripts/inproc_stack.py`` (a sibling module, not a package)."""
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import inproc_stack

    return inproc_stack


async def run_live_analysis(
    manifest: ScenarioManifest,
    data_root: Path,
    replay_root: Path,
    env: dict[str, str],
    *,
    max_tokens: int,
) -> tuple[AnalysisRun, Recorder]:
    """FR-340 steps 1-4 (see the module docstring).

    Before the live call, anything wrong raises :class:`Refused` (exit 2, nothing paid): the
    investigation create is not 201, a specialist replay does not complete (missing or stale
    recording), a batch is rejected, or the budget left is below ``NEXUS_MIN_ANALYSIS_TOKENS``.
    After the live call nothing raises: a step-4 failure becomes an ``AnalysisRun.errors`` entry,
    i.e. a gate failure (exit 1, nothing written)."""
    from nexus_analysis.aliases import alias_findings
    from nexus_analysis.pipeline import run as analysis_run
    from nexus_contracts.api.assessments import AssessmentSubmissionResponse
    from nexus_contracts.api.context import ContextInvestigationCreate, InvestigationContext
    from nexus_contracts.scenario import load_agent_manifest
    from nexus_shared.llm import RecordingProvider, ReplayLLMProvider, TokenBudget
    from nexus_shared.security import ORCHESTRATOR, TASK_GRANT_HEADER
    from nexus_shared.task_grant import mint

    ips = _inproc_stack()
    scenario = manifest.scenario_id
    agent_manifest = load_agent_manifest(data_root / "agent-manifests" / f"{scenario}.json")
    fixtures_root = data_root / "fixtures"
    (template,) = [t for t in manifest.template.tasks if t.agent is AgentId.ANALYSIS]
    min_tokens = min_analysis_tokens(env)

    with tempfile.TemporaryDirectory(prefix="nexus-record-") as tmp:
        async with await ips.context_only(Path(tmp)) as cs:
            orchestrator = cs.client(ORCHESTRATOR)
            investigation_id = f"inv_{_ulid()}"
            body = ContextInvestigationCreate.from_manifest(investigation_id, manifest)
            r = await orchestrator.post("/v1/investigations", json=body.model_dump(mode="json"))
            if r.status_code != 201:
                raise Refused(
                    f"creating the investigation in the in-process Context Service failed "
                    f"({r.status_code}); no live call was made"
                )

            # 2. Specialists in replay, batches submitted as each agent.
            replay = ReplayLLMProvider(replay_root)
            used = 0
            for agent in SPECIALISTS:
                request = build_task_request(
                    manifest, agent, max_tokens=max_tokens, investigation_id=investigation_id
                )
                outcome = await _pipeline_run(agent)(
                    request,
                    provider=replay,
                    manifest=agent_manifest,
                    fixtures_root=fixtures_root,
                    budget=TokenBudget(request.token_budget),
                )
                if _status_violation(outcome):
                    raise Refused(
                        f"{agent} replay of {scenario} did not complete "
                        f"({_status_violation(outcome)[0]}); its recording under "
                        f"{replay_root / agent.value / scenario} is missing or stale: re-record "
                        f"it with --agent {agent}"
                    )
                used += outcome.usage.total_tokens
                if outcome.batch is not None:
                    submitted = await cs.agent_client(agent).submit_batch(outcome.batch)
                    if submitted.error is not None:
                        raise Refused(
                            f"{agent} batch rejected by the in-process Context Service "
                            f"({submitted.error.value}); no live call was made"
                        )

            # Mirror the orchestrator's between-tasks check (FR-310): no analysis task below it.
            left = max_tokens - used
            if left < min_tokens:
                raise Refused(
                    f"budget left for analysis is {left} tokens (cap {max_tokens} - specialists "
                    f"{used}), below NEXUS_MIN_ANALYSIS_TOKENS={min_tokens}; the orchestrator "
                    f"would end PARTIAL(budget_exceeded). No live call was made"
                )

            # 3. Analysis live, with a real reader and a minted grant (FR-310 request shape).
            deadline = datetime.now(UTC) + ANALYSIS_DEADLINE
            task_id = f"tsk_{_ulid()}"
            grant = mint(
                ips.GRANT_SECRET.encode(),
                task_id=task_id,
                investigation_id=investigation_id,
                exp=deadline + ANALYSIS_GRANT_GRACE,
            )
            request = TaskRequest(
                task_id=task_id,
                investigation_id=investigation_id,
                task_type=template.task_type,
                objective=manifest.objective,
                input_refs=[],
                scenario_id=scenario,
                classification_ceiling=Classification.DEMO_MID,
                attempt=1,
                token_budget=left,
                deadline=deadline,
                contract_version=ANALYSIS_CONTRACT_VERSION,
                trace_context=TraceContext(
                    traceparent=f"00-{os.urandom(16).hex()}-{os.urandom(8).hex()}-01"
                ),
                missing_sources=[],
                task_grant=grant,
            )
            inner = live_provider(env.get("OPENAI_MODEL_ANALYSIS") or DEFAULT_ANALYSIS_MODEL, env)
            capture = ips.CapturingProvider(inner)
            recorder = RecordingProvider(capture)
            reader = _KeepingReader(
                cs.agent_client(AgentId.ANALYSIS).reader(investigation_id, task_id, grant)
            )
            try:
                outcome = await analysis_run(
                    request,
                    provider=recorder,
                    manifest=agent_manifest,
                    fixtures_root=fixtures_root,
                    budget=TokenBudget(request.token_budget),
                    context=reader,
                )
            finally:
                await _aclose(inner)

            # 4. After the paid call: submit, then read back every finding (orchestrator
            # clearance: DEMO-HIGH included). Any failure here is a gate violation, never a crash.
            submit_status: int | None = None
            accepted: list[Any] = []
            findings: dict[str, Any] = {}
            aliases: dict[str, str] = {}
            errors: list[str] = []
            stage = "aliasing the analysis context"
            try:
                if reader.ctx is not None:  # the same aliasing the pipeline applied
                    alias_to_id, _ = alias_findings(reader.ctx.findings)
                    aliases = {fid: alias for alias, fid in alias_to_id.items()}
                if outcome.assessment is not None:
                    stage = "submitting the assessment"
                    analysis_http = cs.client(AgentId.ANALYSIS.value, {TASK_GRANT_HEADER: grant})
                    r = await analysis_http.post(
                        "/v1/assessments", json=outcome.assessment.model_dump(mode="json")
                    )
                    submit_status = r.status_code
                    if r.status_code in (200, 201):
                        stage = "reading the assessment response"
                        body = AssessmentSubmissionResponse.model_validate(r.json())
                        accepted = list(body.accepted_edges)
                stage = "reading back the investigation findings"
                r = await orchestrator.get(f"/v1/investigations/{investigation_id}/context")
                r.raise_for_status()
                ctx = InvestigationContext.model_validate(r.json())
                findings = {f.id: f for f in ctx.findings}
            except Exception as exc:  # the paid call is done: report, don't crash
                errors.append(f"after the model call, {stage} failed: {_brief(exc)}")

    prompt_input = json.dumps(capture.inputs, sort_keys=True, ensure_ascii=False, default=str)
    return (
        AnalysisRun(
            outcome=outcome,
            submit_status=submit_status,
            accepted_edges=accepted,
            findings=findings,
            prompt_input=prompt_input,
            aliases=aliases,
            errors=errors,
        ),
        recorder,
    )


class _KeepingReader:
    """Wraps the analysis ``ContextReader`` and keeps the context it returned, so the gate's
    diagnostic can show the aliases the model saw."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.ctx: Any = None

    async def get_context(self) -> Any:
        self.ctx = await self.inner.get_context()
        return self.ctx


def _brief(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return f"{type(exc).__name__}: {text[:300]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--agent", required=True, help="agent id, e.g. sigint-agent")
    parser.add_argument("--replay-root", type=Path, default=REPO_ROOT / "data" / "replay")
    parser.add_argument("--data-root", type=Path, default=REPO_ROOT / "data")
    parser.add_argument("--dry-run", action="store_true", help="run and gate, never write")
    args = parser.parse_args(argv)
    env = dict(os.environ)

    try:
        try:
            agent = AgentId(args.agent)
        except ValueError as exc:
            raise Refused(f"unknown agent {args.agent!r}") from exc
        if agent not in SUPPORTED_AGENTS:
            supported = ", ".join(sorted(a.value for a in SUPPORTED_AGENTS))
            raise Refused(f"{agent} has no live pipeline yet (supported: {supported})")
        check_environment(env)
        scenario_dir = args.data_root / "scenarios" / args.scenario
        if not (scenario_dir / "manifest.yaml").is_file():
            raise Refused(f"unknown scenario {args.scenario!r} under {args.data_root}")
        manifest = load_manifest(scenario_dir)
        max_tokens = int(env.get("NEXUS_MAX_TOKENS_PER_INVESTIGATION") or DEFAULT_MAX_TOKENS)
        if agent is AgentId.ANALYSIS:
            missing = missing_specialist_recordings(args.replay_root, args.scenario)
            if missing:
                lines = "".join(f"\n  - {d}" for d in missing)
                raise Refused(
                    f"analysis-agent needs the committed specialist recordings of "
                    f"{args.scenario}; missing:{lines}\nrecord them first with --agent "
                    f"sigint-agent / --agent geoint-agent"
                )
            if not (args.data_root / "agent-manifests" / f"{args.scenario}.json").is_file():
                raise Refused(f"no agent manifest for {args.scenario!r} under {args.data_root}")
            outcome, recorder = asyncio.run(
                run_live_analysis(
                    manifest, args.data_root, args.replay_root, env, max_tokens=max_tokens
                )
            )
        else:
            request = build_task_request(manifest, agent, max_tokens=max_tokens)
            outcome, recorder = asyncio.run(
                run_live(request, manifest, args.data_root / "fixtures", env, agent=agent)
            )
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2

    result = decide_and_write(
        outcome, manifest.oracle, agent, recorder, args.replay_root, args.dry_run
    )
    report(result, args.scenario, agent, args.dry_run)
    if agent is AgentId.ANALYSIS and not result.passed:
        print("\n".join(analysis_diagnostic(outcome)))
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
