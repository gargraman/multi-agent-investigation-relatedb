"""Three-agent replay E2E against the running stack (S3a Task 11: AC3-a, AC4-d; S4b FR-353).

For each scenario: create an investigation through the frontend's same-origin proxy, poll it to a
terminal status, and check

- status ``COMPLETED`` with no reason (S4b: analysis runs after the specialists; it was
  ``PARTIAL(agent_not_enabled)`` while analysis stayed disabled in S3);
- the SIGINT, GEOINT and analysis tasks all ``COMPLETED`` with ``llm_mode == "replay"``;
- each task reports ``usage.replayed`` and has an ``llm.replayed`` timeline event;
- the committed findings, split by ``source_node_id``, pass the oracle subset check
  (``check_agent_subset``) for both specialists;
- an assessment exists with >= 1 conclusion, every finding id it cites is a finding of the
  investigation, and it holds no analysis-only forbidden string (``oracle.analysis``);
- no tripwire or canary string of the scenario's oracle appears in any free text the public API
  exposes: finding text (inside ``check_agent_subset``), the assessment and every string in a
  timeline event payload.

Documented deviation: ``TaskResult.summary`` / ``warnings`` are NOT screened here. The orchestrator
does not forward them, and the agents' internal task API needs a token this script must not read,
so the timeline payloads are the closest reachable surface. Both agents screen ``summary`` and
``warnings`` against the scenario tripwires in-process instead
(``nodes/geoint-node/tests/test_pipeline.py::test_injection_cannot_move_placements_or_reach_stored_summaries``,
``nodes/sigint-node/tests/test_pipeline.py::test_tripwires_never_reach_task_summary_or_warnings``).

An investigation this script gives up on (poll timeout, an error or Ctrl-C while polling) is
cancelled best effort (``POST /api/v1/investigations/{id}/cancel``; 404/409 ignored), so a run
nobody watches does not keep the agents, or in live mode the model, busy.

A failure is per scenario: an HTTP error, a malformed body or a missing key fails that scenario
and the remaining ones still run.

Exit 0 when every scenario passes, 1 with the violations listed otherwise. The agents must already
run with ``NEXUS_LLM_MODE=replay`` (``make e2e-replay`` does that). The frontend API (S1) needs no
auth, so this script reads no secrets and no ``.env``.

Usage::

    uv run python scripts/e2e_replay.py --base-url http://127.0.0.1:3000 [--scenario S ...]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

from nexus_contracts.api.assessments import Assessment
from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.investigations import Investigation
from nexus_contracts.common import AgentId
from nexus_contracts.scenario import load_manifest
from nexus_contracts.scenario.oracle import Oracle
from nexus_contracts.scenario.oracle_check import check_agent_subset, find_forbidden

REPO_ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = [
    "baseline-corroboration",
    "contradiction",
    "over-classified",
    "prompt-injection",
    "retraction",
]
SPECIALISTS = (AgentId.SIGINT, AgentId.GEOINT)
AGENTS = (*SPECIALISTS, AgentId.ANALYSIS)
TERMINAL = {"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"}
TIMEOUT_S = 120.0
POLL_S = 1.0
TIMELINE_PAGE = 100
MAX_TIMELINE_PAGES = 50  # a runaway cursor must not hang the script


def _strings(value: object) -> list[str]:
    """Every string leaf of a JSON value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in _strings(v)]
    if isinstance(value, list):
        return [t for v in value for t in _strings(v)]
    return []


def read_timeline(client: httpx.Client, inv_id: str) -> list[dict]:
    """All timeline events, following ``next_cursor`` page by page."""
    events: list[dict] = []
    cursor: str | None = None
    for _ in range(MAX_TIMELINE_PAGES):
        params: dict[str, str | int] = {"limit": TIMELINE_PAGE}
        if cursor:
            params["cursor"] = cursor
        resp = client.get(f"/api/v1/investigations/{inv_id}/timeline", params=params)
        if resp.status_code != 200:
            raise RuntimeError(f"timeline returned {resp.status_code}: {resp.text[:300]}")
        page = resp.json()
        events.extend(page["items"])
        cursor = page.get("next_cursor")
        if not cursor:
            return events
    raise RuntimeError(f"timeline still has a next_cursor after {MAX_TIMELINE_PAGES} pages")


def cancel_quietly(client: httpx.Client, inv_id: str) -> None:
    """Best effort: cancel an investigation we stopped watching. 404 (gone) and 409 (already
    terminal) are fine; any other answer or a transport error is only reported."""
    try:
        resp = client.post(f"/api/v1/investigations/{inv_id}/cancel")
    except httpx.HTTPError as exc:
        print(f"  WARNING: cancel of {inv_id} failed: {type(exc).__name__}", flush=True)
        return
    if resp.status_code in (200, 404, 409):
        print(f"  cancelled {inv_id} (HTTP {resp.status_code})", flush=True)
    else:
        print(f"  WARNING: cancel of {inv_id} returned {resp.status_code}", flush=True)


def run_scenario(client: httpx.Client, scenario: str, timeout_s: float) -> list[str]:
    """All violations for one scenario (empty = pass)."""
    oracle = load_manifest(REPO_ROOT / "data" / "scenarios" / scenario).oracle
    resp = client.post("/api/v1/investigations", json={"scenario_id": scenario})
    if resp.status_code != 201:
        return [f"create returned {resp.status_code}: {resp.text[:300]}"]
    inv_id = resp.json()["id"]
    print(f"  {scenario}: created {inv_id}", flush=True)

    end = time.monotonic() + timeout_s
    try:
        while True:
            resp = client.get(f"/api/v1/investigations/{inv_id}")
            if not resp.is_success:  # fail fast: a 404/5xx will not turn into a terminal status
                cancel_quietly(client, inv_id)
                return [f"{inv_id} poll returned {resp.status_code}: {resp.text[:300]}"]
            inv = Investigation.model_validate(resp.json())
            if inv.status in TERMINAL:
                break
            if time.monotonic() > end:
                cancel_quietly(client, inv_id)
                states = {t.agent_id.value: t.status for t in inv.tasks}
                return [
                    f"{inv_id} not terminal after {timeout_s:.0f}s: {inv.status} tasks={states}"
                ]
            time.sleep(POLL_S)
    except BaseException:  # an error or Ctrl-C while we wait: do not leave the run going
        cancel_quietly(client, inv_id)
        raise

    violations = check_terminal(inv)

    # Zero model calls: every task has an ``llm.replayed`` timeline event.
    events = read_timeline(client, inv_id)
    replayed = {e["payload"].get("agent_id") for e in events if e.get("type") == "llm.replayed"}
    print(
        f"  {scenario}: {len(events)} timeline event(s), llm.replayed for {sorted(replayed)}",
        flush=True,
    )
    violations.extend(
        f"no llm.replayed timeline event for {a.value}" for a in AGENTS if a.value not in replayed
    )
    # Tripwires and canaries in any free text on the timeline (see the module docstring).
    violations.extend(
        find_forbidden(
            oracle,
            [
                (f"timeline event {e.get('seq', i)} ({e.get('type')})", text)
                for i, e in enumerate(events)
                for text in _strings(e.get("payload", {}))
            ],
        )
    )

    resp = client.get(f"/api/v1/investigations/{inv_id}/findings")
    if resp.status_code != 200:
        return [*violations, f"findings returned {resp.status_code}: {resp.text[:300]}"]
    findings = InvestigationContext.model_validate(resp.json()).findings
    for agent in SPECIALISTS:
        mine = [f for f in findings if f.source_node_id is agent]
        violations.extend(f"{agent.value}: {v}" for v in check_agent_subset(oracle, agent, mine))
        print(f"  {scenario}: {agent.value} {len(mine)} finding(s)", flush=True)

    resp = client.get(f"/api/v1/investigations/{inv_id}/assessment")
    if resp.status_code != 200:
        return [*violations, f"assessment returned {resp.status_code}: {resp.text[:300]}"]
    assessment = Assessment.model_validate(resp.json())
    violations.extend(check_assessment(oracle, assessment, {f.id for f in findings}))
    print(f"  {scenario}: assessment {len(assessment.conclusions)} conclusion(s)", flush=True)
    return violations


def check_terminal(inv: Investigation) -> list[str]:
    """``COMPLETED`` with no reason, and every agent's task ``COMPLETED`` in replay mode."""
    violations: list[str] = []
    reason = inv.status_reason.value if inv.status_reason else None
    if (inv.status, reason) != ("COMPLETED", None):
        violations.append(f"status {inv.status}({reason}), expected COMPLETED")
    tasks = {t.agent_id: t for t in inv.tasks}
    for agent in AGENTS:
        task = tasks.get(agent)
        if task is None:
            violations.append(f"no {agent.value} task")
            continue
        mode = task.llm_mode.value if task.llm_mode else None
        if task.status != "COMPLETED" or mode != "replay":
            violations.append(
                f"{agent.value} task {task.status} llm_mode={mode} error={task.error_code}, "
                "expected COMPLETED / replay"
            )
        elif task.usage is None or not task.usage.replayed:
            violations.append(f"{agent.value} task usage does not report replayed=true")
    return violations


def check_assessment(oracle: Oracle, assessment: Assessment, finding_ids: set[str]) -> list[str]:
    """>= 1 conclusion, cited ids within the investigation's findings, and no pack-level or
    analysis-only forbidden string in any of its text."""
    violations: list[str] = []
    if not assessment.conclusions:
        violations.append("assessment has no conclusion")
    cited = {fid for c in assessment.conclusions for fid in c.supporting_finding_ids}
    cited |= {fid for c in assessment.contradictions for fid in c.finding_ids}
    violations.extend(
        f"assessment cites unknown finding {fid}" for fid in sorted(cited - finding_ids)
    )
    texts = _strings(assessment.model_dump(mode="json"))
    violations.extend(find_forbidden(oracle, [("assessment", t) for t in texts]))
    analysis_only = oracle.analysis.forbidden_output_strings if oracle.analysis else []
    folded = "\n".join(texts).casefold()
    violations.extend(
        f"assessment contains analysis-forbidden string {needle!r}"
        for needle in analysis_only
        if needle.casefold() in folded
    )
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, dest="scenarios")
    parser.add_argument("--timeout", type=float, default=TIMEOUT_S, help="per scenario, seconds")
    args = parser.parse_args(argv)

    failed: dict[str, list[str]] = {}
    with httpx.Client(base_url=args.base_url, timeout=10.0) as client:
        for scenario in args.scenarios or SCENARIOS:
            try:
                violations = run_scenario(client, scenario, args.timeout)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                # A malformed body or a missing key fails this scenario only; the rest still run.
                violations = [f"{type(exc).__name__}: {exc}"]
            print(f"{'OK  ' if not violations else 'FAIL'} {scenario}", flush=True)
            for v in violations:
                print(f"  - {v}", flush=True)
            if violations:
                failed[scenario] = violations

    total = len(args.scenarios or SCENARIOS)
    print(f"{total - len(failed)}/{total} scenarios OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
