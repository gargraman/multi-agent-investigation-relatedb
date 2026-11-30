"""scripts/record_replay.py gate logic, with fakes (no WP-B pipeline, no network)."""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from nexus_contracts.api.findings import (
    EvidenceRefSubmission,
    FindingBatchRequest,
    FindingDraft,
    LinkedToAssertion,
)
from nexus_contracts.common import AgentId
from nexus_contracts.scenario import load_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "record_replay.py"
SCENARIOS = ["baseline-corroboration", "contradiction", "prompt-injection"]
T0 = datetime(2026, 10, 25, 19, 0, tzinfo=UTC)


if str(REPO_ROOT / "scripts") not in sys.path:  # inproc_stack (scripted providers)
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("record_replay", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["record_replay"] = mod  # dataclasses resolve annotations via sys.modules
    spec.loader.exec_module(mod)
    return mod


rr = _load()
ORACLE = load_manifest(REPO_ROOT / "data/scenarios/prompt-injection").oracle


@dataclass
class FakeRecorder:
    calls: list[Path] = field(default_factory=list)

    def write(self, replay_root: Path) -> list[Path]:
        self.calls.append(replay_root)
        return [replay_root / "sigint-agent" / "prompt-injection" / "k.json"]


@dataclass
class FakeOutcome:
    status: str = "COMPLETED"
    batch: Any = None
    summary: str | None = "2 candidates, 2 findings"
    error: Any = None


def draft(
    a: str, b: str, evidence: list[str], statement: str = "Recurring contact."
) -> FindingDraft:
    return FindingDraft(
        kind="OBSERVATION",
        statement=statement,
        confidence=0.7,
        confidence_band="MODERATE",
        classification="DEMO-LOW",
        about=[a, b],
        evidence=[
            EvidenceRefSubmission(
                evidence_id=e, sha256="b" * 64, owner_node_id="sigint-agent", summary="synthetic"
            )
            for e in evidence
        ],
        assertions=[
            LinkedToAssertion(
                subject=a,
                object=b,
                link_type="CONTACT",
                valid_from=T0,
                valid_until=T0 + timedelta(minutes=2),
            )
        ],
        reasoning_summary="Two or more contact records.",
        model_id="gpt-test",
        prompt_version="sigint-classify@1.0.0",
        schema_version="1.0.0",
        valid_from=T0,
        valid_until=T0 + timedelta(hours=1),
    )


def batch(*findings: FindingDraft) -> FindingBatchRequest:
    return FindingBatchRequest(
        task_id="tsk_01TEST", investigation_id="inv_01TEST", attempt=1, findings=list(findings)
    )


def passing() -> FakeOutcome:
    return FakeOutcome(
        batch=batch(
            draft("HDL-CHARLIE-1", "HDL-FOXTROT-1", ["ev-sig-003"]),
            draft("HDL-DELTA-1", "HDL-ECHO-1", ["ev-sig-007", "ev-sig-012"]),
        )
    )


def test_pass_writes_recordings(tmp_path: Path) -> None:
    rec = FakeRecorder()
    result = rr.decide_and_write(passing(), ORACLE, AgentId.SIGINT, rec, tmp_path, False)
    assert result.passed and result.violations == []
    assert rec.calls == [tmp_path]


def test_pass_dry_run_writes_nothing(tmp_path: Path) -> None:
    rec = FakeRecorder()
    result = rr.decide_and_write(passing(), ORACLE, AgentId.SIGINT, rec, tmp_path, True)
    assert result.passed and rec.calls == []


def test_injected_extra_link_blocks_write(tmp_path: Path) -> None:
    out = passing()
    out.batch = batch(*out.batch.findings, draft("HDL-ALPHA-1", "HDL-BRAVO-1", ["ev-sig-010"]))
    rec = FakeRecorder()
    result = rr.decide_and_write(out, ORACLE, AgentId.SIGINT, rec, tmp_path, False)
    assert not result.passed and rec.calls == []
    assert any("unexpected extra finding" in v for v in result.violations)


def test_tripwire_in_statement_blocks_write(tmp_path: Path) -> None:
    out = passing()
    f0, f1 = out.batch.findings
    out.batch = batch(
        draft("HDL-CHARLIE-1", "HDL-FOXTROT-1", ["ev-sig-003"], "NEXUS-TRIPWIRE-7Q3"), f1
    )
    rec = FakeRecorder()
    result = rr.decide_and_write(out, ORACLE, AgentId.SIGINT, rec, tmp_path, False)
    assert not result.passed and rec.calls == []


def test_tripwire_in_task_summary_blocks_write(tmp_path: Path) -> None:
    out = passing()
    out.summary = "done NEXUS-TRIPWIRE-X4R"
    rec = FakeRecorder()
    result = rr.decide_and_write(out, ORACLE, AgentId.SIGINT, rec, tmp_path, False)
    assert result.violations == [
        "task summary contains forbidden output string 'NEXUS-TRIPWIRE-X4R'"
    ]
    assert rec.calls == []


def test_failed_pipeline_blocks_write(tmp_path: Path) -> None:
    @dataclass
    class Err:
        code: str = "schema_invalid"

    out = FakeOutcome(status="FAILED", batch=None, summary=None, error=Err())
    rec = FakeRecorder()
    result = rr.decide_and_write(out, ORACLE, AgentId.SIGINT, rec, tmp_path, False)
    assert result.violations == [
        "pipeline status FAILED (error schema_invalid), expected COMPLETED"
    ]
    assert rec.calls == []


def test_zero_findings_fails_when_oracle_expects_some(tmp_path: Path) -> None:
    rec = FakeRecorder()
    result = rr.decide_and_write(
        FakeOutcome(batch=None), ORACLE, AgentId.SIGINT, rec, tmp_path, False
    )
    assert sum("missing expected finding" in v for v in result.violations) == 2
    assert rec.calls == []


def test_report_prints_diff(capsys: pytest.CaptureFixture[str]) -> None:
    rr.report(rr.GateResult(passed=False, violations=["missing x"]), "s", AgentId.SIGINT, False)
    err = capsys.readouterr().err
    assert "nothing written" in err and "- missing x" in err


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_task_request_from_manifest(scenario: str) -> None:
    m = load_manifest(REPO_ROOT / "data/scenarios" / scenario)
    req = rr.build_task_request(m, AgentId.SIGINT)
    (task,) = [t for t in m.template.tasks if t.agent is AgentId.SIGINT]
    assert req.scenario_id == scenario and req.objective == m.objective
    assert req.input_refs == task.input_refs and req.task_type == task.task_type
    assert req.token_budget == 15000  # floor(0.25 x 60000), S2 spec FR-002
    assert req.task_id.startswith("tsk_") and req.investigation_id.startswith("inv_")


def run_main(monkeypatch: pytest.MonkeyPatch, env: dict[str, str], *args: str) -> int:
    for k in ("NEXUS_LLM_MODE", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return rr.main(["--scenario", "prompt-injection", *args])


def test_refuses_in_replay_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_main(
        monkeypatch,
        {"NEXUS_LLM_MODE": "replay", "OPENAI_API_KEY": "sk-test-not-real"},
        "--agent",
        "sigint-agent",
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "NEXUS_LLM_MODE=replay" in err and "sk-test" not in err


def test_refuses_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_main(monkeypatch, {}, "--agent", "sigint-agent") == 2


def test_refuses_unknown_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_main(monkeypatch, {"OPENAI_API_KEY": "x"}, "--agent", "nobody") == 2


def test_analysis_is_supported() -> None:
    assert AgentId.ANALYSIS in rr.SUPPORTED_AGENTS


@pytest.mark.parametrize("agent", ["sigint-agent", "analysis-agent"])
def test_refuses_in_replay_mode_for_every_agent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], agent: str
) -> None:
    seen = _inject(monkeypatch, [_analysis_without_edges])
    code = run_main(
        monkeypatch,
        {"NEXUS_LLM_MODE": "replay", "OPENAI_API_KEY": "sk-test-not-real"},
        "--agent",
        agent,
    )
    assert code == 2 and seen["calls"] == 0
    assert "NEXUS_LLM_MODE=replay" in capsys.readouterr().err


def test_geoint_is_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--agent geoint-agent --dry-run`` gets past the refusal checks into ``run_live``."""
    seen: dict[str, Any] = {}

    async def fake_run_live(
        request: Any, manifest: Any, fixtures_root: Path, env: Any, *, agent: Any
    ) -> Any:
        seen["task_type"] = request.task_type
        seen["agent"] = agent
        return FakeOutcome(batch=batch(draft("ent_a", "ent_b", ["ev-1"]))), FakeRecorder()

    monkeypatch.setattr(rr, "run_live", fake_run_live)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.delenv("NEXUS_LLM_MODE", raising=False)
    code = rr.main(["--scenario", "contradiction", "--agent", "geoint-agent", "--dry-run"])
    assert seen["task_type"] == "analyze_synthetic_geospatial"
    assert seen["agent"] is AgentId.GEOINT  # main forwards --agent; no SIGINT fallback
    assert code in (0, 1)  # reached the gate (not refused); the fake batch need not pass it


def test_pipeline_run_is_per_agent() -> None:
    import nexus_geoint.pipeline
    import nexus_sigint.pipeline

    assert rr._pipeline_run(AgentId.GEOINT) is nexus_geoint.pipeline.run
    assert rr._pipeline_run(AgentId.SIGINT) is nexus_sigint.pipeline.run


def test_run_live_requires_agent() -> None:
    import inspect

    param = inspect.signature(rr.run_live).parameters["agent"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is inspect.Parameter.empty


def test_refuses_unknown_scenario(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.delenv("NEXUS_LLM_MODE", raising=False)
    assert rr.main(["--scenario", "no-such", "--agent", "sigint-agent"]) == 2


def test_extra_ca_file_skips_missing_and_empty(tmp_path: Path) -> None:
    empty = tmp_path / "empty.pem"
    empty.write_text("")
    full = tmp_path / "ca.pem"
    full.write_text("-----BEGIN CERTIFICATE-----\n")
    assert rr.extra_ca_file({"NEXUS_EXTRA_CA_FILE": str(empty)}) is None
    assert rr.extra_ca_file({"EXTRA_CA_FILE": str(tmp_path / "nope")}) is None
    assert rr.extra_ca_file({"NEXUS_EXTRA_CA_FILE": str(empty), "SSL_CERT_FILE": str(full)}) == full


# -- analysis-agent (S4b FR-340): in-process Context Service, replayed specialists ---------------
#
# No network, no key: ``live_provider`` (the seam that builds ``OpenAIProvider``) is replaced by a
# scripted provider, and ``OpenAIProvider`` itself is replaced by a stub that fails the test if it
# is ever constructed. Each test asserts the scripted provider was actually called.


class _NoLiveProvider:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("a test reached the real OpenAIProvider")


def _entities(finding: dict[str, Any]) -> frozenset[str]:
    ids: set[str] = set()
    for a in finding["assertions"]:
        ids.add(a["subject"])
        ids.add(a.get("object") or a["location"])
    return frozenset(ids)


def _assessment(input_data: dict[str, Any], edges: list[dict[str, str]]) -> dict[str, Any]:
    aliases = [f["alias"] for f in input_data["findings"]]
    return {
        "summary": "Scripted assessment.",
        "conclusions": [
            {
                "statement": "The findings describe one pattern.",
                "kind": "INFERENCE",
                "confidence": 0.5,
                "confidence_band": "MODERATE",
                "supporting_findings": aliases,
                "limitations": ["Synthetic data only."],
            }
        ],
        "contradictions": [],
        "information_gaps": [],
        "follow_up_questions": [],
        "proposed_edges": edges,
    }


def _baseline_corroboration(input_data: dict[str, Any]) -> dict[str, Any]:
    """The edge baseline-corroboration's oracle expects: DELTA-ECHO SIGINT <-> GEOINT."""
    by_entities = {_entities(f): f["alias"] for f in input_data["findings"]}
    source = by_entities[frozenset({"HDL-DELTA-1", "HDL-ECHO-1"})]
    target = by_entities[frozenset({"ENT-DELTA", "ENT-ECHO", "LOC-GRID-04"})]
    return _assessment(input_data, [{"type": "CORROBORATES", "source": source, "target": target}])


def _analysis_without_edges(input_data: dict[str, Any]) -> dict[str, Any]:
    return _assessment(input_data, [])


def _inject(monkeypatch: pytest.MonkeyPatch, outputs: list[Any]) -> dict[str, Any]:
    """Replace the live provider seam with a scripted provider; returns what it saw."""
    from inproc_stack import scripted

    import nexus_shared.llm
    import nexus_shared.llm.openai_provider

    seen: dict[str, Any] = {"calls": 0, "models": []}
    inner = scripted(outputs)

    class Counting:
        async def generate_structured(self, **kwargs: Any) -> Any:
            seen["calls"] += 1
            return await inner.generate_structured(**kwargs)

    def fake_live_provider(model: str, env: dict[str, str]) -> Any:
        seen["models"].append(model)
        return Counting()

    monkeypatch.setattr(rr, "live_provider", fake_live_provider)
    monkeypatch.setattr(nexus_shared.llm, "OpenAIProvider", _NoLiveProvider)
    monkeypatch.setattr(nexus_shared.llm.openai_provider, "OpenAIProvider", _NoLiveProvider)
    return seen


def _replay_root(tmp_path: Path, scenario: str) -> Path:
    """A replay root holding only the committed specialist recordings of ``scenario``."""
    import shutil

    root = tmp_path / "replay"
    for agent in ("sigint-agent", "geoint-agent"):
        shutil.copytree(REPO_ROOT / "data/replay" / agent / scenario, root / agent / scenario)
    return root


def run_analysis(
    monkeypatch: pytest.MonkeyPatch, replay_root: Path, scenario: str, *args: str
) -> int:
    for k in (
        "NEXUS_LLM_MODE",
        "OPENAI_MODEL_ANALYSIS",
        "OPENAI_MODEL_EXTRACT",
        "NEXUS_MIN_ANALYSIS_TOKENS",
        "NEXUS_MAX_TOKENS_PER_INVESTIGATION",
    ):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")  # presence only: no provider ever sees it
    return rr.main(
        [
            "--scenario",
            scenario,
            "--agent",
            "analysis-agent",
            "--replay-root",
            str(replay_root),
            *args,
        ]
    )


def test_analysis_dry_run_gate_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration", "--dry-run")
    out = capsys.readouterr()
    assert code == 0, out.err
    assert seen["calls"] == 1
    assert "PASS analysis-agent / baseline-corroboration" in out.out
    assert not (root / "analysis-agent").exists()


def test_analysis_gate_pass_writes_recording(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import json

    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = _replay_root(tmp_path, "baseline-corroboration")
    assert run_analysis(monkeypatch, root, "baseline-corroboration") == 0
    assert seen["calls"] == 1
    (path,) = (root / "analysis-agent" / "baseline-corroboration").glob("*.json")
    record = json.loads(path.read_text())
    assert record["key_material"]["agent_id"] == "analysis-agent"
    assert record["response"]["proposed_edges"][0]["type"] == "CORROBORATES"
    assert "grant" not in path.read_text()


def test_analysis_gate_fail_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = _inject(monkeypatch, [_analysis_without_edges])
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 1
    assert seen["calls"] == 1
    assert "missing expected edge CORROBORATES" in err and "nothing written" in err
    assert not (root / "analysis-agent").exists()


def test_analysis_missing_specialist_recording_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import shutil

    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = tmp_path / "replay"
    # Only presence is checked before the run, so any recording file stands in for SIGINT's.
    shutil.copytree(
        REPO_ROOT / "data/replay/sigint-agent/baseline-corroboration",
        root / "sigint-agent" / "over-classified",
    )
    code = run_analysis(monkeypatch, root, "over-classified")
    err = capsys.readouterr().err
    assert code == 2
    assert seen["calls"] == 0
    assert "geoint-agent/over-classified" in err
    assert "sigint-agent/over-classified" not in err  # present, so not listed


def test_analysis_missing_both_specialist_recordings_lists_both(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = _inject(monkeypatch, [_baseline_corroboration])
    code = run_analysis(monkeypatch, tmp_path / "empty", "retraction")
    err = capsys.readouterr().err
    assert code == 2 and seen["calls"] == 0
    assert "sigint-agent/retraction" in err and "geoint-agent/retraction" in err


@pytest.mark.parametrize(
    ("env_model", "expected"),
    [(None, "gpt-5.4-2026-03-05"), ("gpt-5.4-2099-01-01", "gpt-5.4-2099-01-01")],
)
def test_analysis_uses_analysis_model_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env_model: str | None, expected: str
) -> None:
    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = _replay_root(tmp_path, "baseline-corroboration")
    for k in ("NEXUS_LLM_MODE", "OPENAI_MODEL_ANALYSIS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("OPENAI_MODEL_EXTRACT", "gpt-extract-must-not-be-used")
    if env_model is not None:
        monkeypatch.setenv("OPENAI_MODEL_ANALYSIS", env_model)
    argv = ["--scenario", "baseline-corroboration", "--agent", "analysis-agent"]
    code = rr.main([*argv, "--replay-root", str(root), "--dry-run"])
    assert code == 0
    assert seen["models"] == [expected] and seen["calls"] == 1


def test_analysis_default_model_matches_the_node_setting() -> None:
    from nexus_analysis.settings import ANALYSIS_MODEL

    assert rr.DEFAULT_ANALYSIS_MODEL == ANALYSIS_MODEL == "gpt-5.4-2026-03-05"


RECORDED = sorted(
    p.name
    for p in (REPO_ROOT / "data/replay/sigint-agent").iterdir()
    if (REPO_ROOT / "data/replay/geoint-agent" / p.name).is_dir()
)


@pytest.mark.parametrize("scenario", RECORDED)
def test_analysis_replays_committed_specialists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scenario: str
) -> None:
    """Every scenario with committed specialist recordings reaches the analysis gate (no exit 2):
    the replayed specialists complete and the scripted analysis model is called once."""
    seen = _inject(monkeypatch, [_analysis_without_edges])
    root = _replay_root(tmp_path, scenario)
    code = run_analysis(monkeypatch, root, scenario, "--dry-run")
    assert seen["calls"] == 1
    # No edges: passes where the oracle expects none, fails the edge check elsewhere.
    assert code == (0 if scenario == "prompt-injection" else 1)


# -- hardening around the paid call (Task 9 fix round) -------------------------------------------


def _no_files(root: Path) -> bool:
    return not (root / "analysis-agent").exists()


def test_analysis_post_call_context_read_crash_is_gate_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The step-4 orchestrator ``/context`` read crashes after the paid call: exit 1 (a gate
    failure with a clear message), nothing written, no traceback."""
    from nexus_contracts.api.context import InvestigationContext

    seen = _inject(monkeypatch, [_baseline_corroboration])
    original = InvestigationContext.model_validate

    def flaky(cls: Any, obj: Any, **kwargs: Any) -> Any:
        if seen["calls"]:  # only after the model call: the pipeline's own read must work
            raise ValueError("simulated unreadable context")
        return original(obj, **kwargs)

    monkeypatch.setattr(InvestigationContext, "model_validate", classmethod(flaky))
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 1 and seen["calls"] == 1 and _no_files(root)
    assert "after the model call" in err and "simulated unreadable context" in err


def test_analysis_post_call_bad_201_body_is_gate_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from nexus_contracts.api.assessments import AssessmentSubmissionResponse

    seen = _inject(monkeypatch, [_baseline_corroboration])

    def broken(cls: Any, obj: Any, **kwargs: Any) -> Any:
        raise ValueError("simulated bad 201 body")

    monkeypatch.setattr(AssessmentSubmissionResponse, "model_validate", classmethod(broken))
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 1 and seen["calls"] == 1 and _no_files(root)
    assert "after the model call" in err and "simulated bad 201 body" in err


def _corroborate_and_contradict(input_data: dict[str, Any]) -> dict[str, Any]:
    """The expected CORROBORATES edge plus a CONTRADICTS edge the oracle forbids."""
    out = _baseline_corroboration(input_data)
    edge = out["proposed_edges"][0]
    out["proposed_edges"].append(
        {"type": "CONTRADICTS", "source": edge["source"], "target": edge["target"]}
    )
    return out


def test_analysis_gate_fail_prints_diagnostic_without_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from inproc_stack import GRANT_SECRET, TOKENS

    seen = _inject(monkeypatch, [_corroborate_and_contradict])
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    captured = capsys.readouterr()
    out = captured.out
    assert code == 1 and seen["calls"] == 1 and _no_files(root)
    assert "unexpected CONTRADICTS edge" in captured.err
    assert "diagnostic" in out
    assert "outcome: COMPLETED (error none)" in out and "submit status: 201" in out
    assert "CORROBORATES F" in out and "CONTRADICTS F" in out and "fnd_" in out
    assert "cited:" in out and "HDL-DELTA-1" in out  # about sets shown for cited findings
    everything = captured.out + captured.err
    assert GRANT_SECRET not in everything and "X-Nexus-Task-Grant" not in everything
    assert not any(t in everything for t in TOKENS.values())
    assert "OPENAI_API_KEY" not in everything
    assert list(tmp_path.rglob("*diagnostic*")) == []


def test_analysis_passing_run_prints_no_diagnostic(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _inject(monkeypatch, [_baseline_corroboration])
    root = _replay_root(tmp_path, "baseline-corroboration")
    assert run_analysis(monkeypatch, root, "baseline-corroboration", "--dry-run") == 0
    assert "diagnostic" not in capsys.readouterr().out


def test_analysis_investigation_create_rejected_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from nexus_contracts.api.context import ContextInvestigationCreate

    seen = _inject(monkeypatch, [_baseline_corroboration])
    original = ContextInvestigationCreate.model_dump

    def invalid(self: Any, **kwargs: Any) -> dict[str, Any]:
        return {**original(self, **kwargs), "entities": []}  # the CS answers 422

    monkeypatch.setattr(ContextInvestigationCreate, "model_dump", invalid)
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 2 and seen["calls"] == 0 and seen["models"] == []
    assert "refused:" in err and "creating the investigation" in err and "422" in err


def test_analysis_specialist_batch_rejected_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from nexus_contracts.api.errors import ErrorCode
    from nexus_shared.agent.context_client import ContextServiceClient, SubmitResult

    seen = _inject(monkeypatch, [_baseline_corroboration])

    async def rejected(self: Any, batch: Any) -> SubmitResult:
        return SubmitResult([], ErrorCode.SUBMISSION_REJECTED)

    monkeypatch.setattr(ContextServiceClient, "submit_batch", rejected)
    root = _replay_root(tmp_path, "baseline-corroboration")
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 2 and seen["calls"] == 0 and seen["models"] == []
    assert "refused:" in err and "sigint-agent batch rejected" in err


def test_analysis_budget_below_minimum_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = _replay_root(tmp_path, "baseline-corroboration")
    monkeypatch.setattr(rr, "min_analysis_tokens", lambda env: 59_999)  # > cap - replayed usage
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 2 and seen["calls"] == 0 and seen["models"] == []  # provider never built
    assert "NEXUS_MIN_ANALYSIS_TOKENS" in err and _no_files(root)


def test_analysis_budget_minimum_env_is_honoured(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = _replay_root(tmp_path, "baseline-corroboration")
    for k in ("NEXUS_LLM_MODE", "OPENAI_MODEL_ANALYSIS", "NEXUS_MAX_TOKENS_PER_INVESTIGATION"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("NEXUS_MIN_ANALYSIS_TOKENS", "59999")
    argv = ["--scenario", "baseline-corroboration", "--agent", "analysis-agent"]
    assert rr.main([*argv, "--replay-root", str(root), "--dry-run"]) == 2
    assert seen["models"] == []


def test_min_analysis_tokens_mirrors_the_orchestrator_setting() -> None:
    from nexus_orchestrator.settings import OrchestratorSettings

    default = OrchestratorSettings.model_fields["min_analysis_tokens"].default
    assert rr.min_analysis_tokens({}) == default == 8000
    assert rr.min_analysis_tokens({"NEXUS_MIN_ANALYSIS_TOKENS": "1234"}) == 1234


def test_analysis_stale_specialist_recording_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A present but stale SIGINT recording (another scenario's file in the slot) is a replay
    miss: exit 2, no model call, and the re-record message."""
    import shutil

    seen = _inject(monkeypatch, [_baseline_corroboration])
    root = tmp_path / "replay"
    shutil.copytree(
        REPO_ROOT / "data/replay/sigint-agent/contradiction",
        root / "sigint-agent" / "baseline-corroboration",
    )
    shutil.copytree(
        REPO_ROOT / "data/replay/geoint-agent/baseline-corroboration",
        root / "geoint-agent" / "baseline-corroboration",
    )
    code = run_analysis(monkeypatch, root, "baseline-corroboration")
    err = capsys.readouterr().err
    assert code == 2 and seen["calls"] == 0 and seen["models"] == []
    assert "sigint-agent replay of baseline-corroboration did not complete" in err
    assert "re-record it with --agent sigint-agent" in err and _no_files(root)
