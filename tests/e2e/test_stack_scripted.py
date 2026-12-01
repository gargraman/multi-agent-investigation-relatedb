"""Scripted-provider E2E over the in-process stack (S4b Task 8; spec §13 AC6-e, AC7-e, Partial-a,
Budget-a, Grant-a; Review Focus 2 and 5).

The real Context Service, orchestrator and the three agents run in one event loop
(``scripts/inproc_stack.py``). Only the LLM is replaced: every agent gets a scripted provider, so
no recording and no network call is involved. Waits are condition polls with generous timeouts,
never fixed sleeps.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from inproc_stack import (
    TOKENS,
    Stack,
    analysis_output,
    geoint_output,
    run_investigation,
    scripted,
    sigint_output,
    stack,
    wait_until,
)

from nexus_contracts.api.assessments import Assessment
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.api.investigations import Investigation
from nexus_contracts.api.states import InvestigationStatus as I
from nexus_contracts.api.states import OrchestratorTaskState as T
from nexus_contracts.common import AgentId
from nexus_shared.llm import LLMUnavailableError
from nexus_shared.security import TASK_GRANT_HEADER, TASK_ID_HEADER

SIG, GEO, ANA = AgentId.SIGINT, AgentId.GEOINT, AgentId.ANALYSIS
SCENARIO = "baseline-corroboration"
GEOINT_GAP = "GEOINT agent did not complete; its source is missing from this assessment."
TIMEOUT = 60.0


def providers(**overrides: Any) -> dict[AgentId, Any]:
    base = {
        SIG: scripted([sigint_output]),
        GEO: scripted([geoint_output]),
        ANA: scripted([analysis_output]),
    }
    base.update({AgentId(k.replace("_", "-") + "-agent"): v for k, v in overrides.items()})
    return base


class Gate:
    """An analysis response that blocks: ``entered`` is set once the provider is called, and the
    call waits for ``release`` (which a cancelled asyncio task never sees)."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, input_data: dict[str, Any]) -> dict[str, Any]:
        self.entered.set()
        await self.release.wait()
        return analysis_output(input_data)


async def statuses(s: Stack, inv_id: str) -> list[str]:
    r = await s.client.get(f"/api/v1/investigations/{inv_id}/timeline", params={"limit": 100})
    assert r.status_code == 200, r.text
    return [
        e["payload"]["to_status"]
        for e in r.json()["items"]
        if e["type"] == "investigation.status_changed"
    ]


async def assessment(s: Stack, inv_id: str) -> Assessment:
    r = await s.client.get(f"/api/v1/investigations/{inv_id}/assessment")
    assert r.status_code == 200, r.text
    return Assessment.model_validate(r.json())


async def assessment_nodes(s: Stack, inv_id: str | None = None) -> list[dict[str, Any]]:
    """Assessment nodes in the Context Service graph (all, or one investigation's)."""
    if inv_id is None:
        return await s.graph("MATCH (a:Assessment) RETURN a.id AS id, a.attempt AS attempt")
    return await s.graph(
        "MATCH (a:Assessment)-[:BELONGS_TO]->(:Investigation {id: $inv}) "
        "RETURN a.id AS id, a.attempt AS attempt",
        {"inv": inv_id},
    )


def task_of(inv: Investigation, agent: AgentId):
    [task] = [t for t in inv.tasks if t.agent_id is agent]
    return task


async def get(s: Stack, inv_id: str) -> Investigation:
    r = await s.client.get(f"/api/v1/investigations/{inv_id}")
    assert r.status_code == 200, r.text
    return Investigation.model_validate(r.json())


async def create(s: Stack) -> str:
    r = await s.client.post("/api/v1/investigations", json={"scenario_id": SCENARIO})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# -- AC6-e / AC7-e ------------------------------------------------------------------------------


async def test_full_run_completes(tmp_path: Path) -> None:
    async with stack(tmp_path, providers=providers()) as s:
        inv = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT)
        timeline = await statuses(s, inv.id)
        body = await assessment(s, inv.id)
        nodes = await assessment_nodes(s, inv.id)
        analysis = task_of(inv, ANA)
        uses = await s.graph(
            "MATCH (:Assessment {id: $id})-[:USES_FINDING]->(f:Finding) RETURN f.id AS id",
            {"id": body.assessment_id},
        )
        receipt = await s.graph(
            "MATCH (:Investigation {id: $inv})-[:CONTAINS]->(f:Finding)<-[:RETURNED]-"
            "(a:AuditEvent {caller: 'analysis-agent', task_id: $task}) "
            "RETURN DISTINCT f.id AS id",
            {"inv": inv.id, "task": analysis.id},
        )
        prompt_inputs = {agent: s.prompt_inputs(agent) for agent in (SIG, GEO, ANA)}
        span_names = {sp.name for sp in s.spans(ANA)}
        messages = [r.getMessage() for r in s.log_records(ANA)]

    assert (inv.status, inv.status_reason) == (I.COMPLETED, None)
    assert timeline == ["CREATED", "RUNNING", "ANALYZING", "COMPLETED"]
    assert [n["id"] for n in nodes] == [inv.assessment_id] == [body.assessment_id]
    assert len(body.conclusions) >= 1
    assert analysis.status is T.COMPLETED and analysis.attempt == 1

    cited = {fid for c in body.conclusions for fid in c.supporting_finding_ids}
    cited |= {fid for c in body.contradictions for fid in c.finding_ids}
    cited |= {row["id"] for row in uses}
    receipt_ids = {row["id"] for row in receipt}
    assert cited and cited <= receipt_ids

    # the harness surfaces: one analysis prompt, its spans, its own logs
    assert [len(prompt_inputs[a]) for a in (SIG, GEO, ANA)] == [1, 1, 1]
    assert prompt_inputs[SIG][0]["candidates"] and prompt_inputs[GEO][0]["candidates"]
    assert len(prompt_inputs[ANA][0]["findings"]) == len(receipt_ids)
    assert "task.run" in span_names
    assert "task finished" in messages


# -- Partial-a (Ruling R4) ----------------------------------------------------------------------


async def test_partial_a_geoint_failed(tmp_path: Path) -> None:
    """GEOINT enabled, but its provider fails: GEOINT ends FAILED, analysis runs with
    ``missing_sources=[geoint-agent]`` and the fixed GEOINT gap line first, investigation PARTIAL.
    """
    down = scripted([LLMUnavailableError("geoint provider down (scripted)")])
    async with stack(tmp_path, providers=providers(geoint=down)) as s:
        inv = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT)
        [request] = s.task_requests(ANA)
        body = await assessment(s, inv.id)

    assert task_of(inv, SIG).status is T.COMPLETED
    assert task_of(inv, GEO).status is T.FAILED
    assert request.missing_sources == [GEO]
    assert body.information_gaps[0] == GEOINT_GAP
    # analysis COMPLETED with a specialist missing: PARTIAL with that specialist's reason
    assert (inv.status, inv.status_reason) == (I.PARTIAL, ErrorCode.LLM_UNAVAILABLE)
    assert inv.assessment_id == body.assessment_id


async def test_partial_a_geoint_never_enabled(tmp_path: Path) -> None:
    """Variant: GEOINT never enabled ends PARTIAL(agent_not_enabled); still a missing source."""
    async with stack(tmp_path, providers=providers(), enabled=(SIG, ANA)) as s:
        inv = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT)
        [request] = s.task_requests(ANA)
        body = await assessment(s, inv.id)

    assert sorted(t.agent_id for t in inv.tasks) == [ANA, SIG]
    assert request.missing_sources == [GEO]
    assert body.information_gaps[0] == GEOINT_GAP
    assert (inv.status, inv.status_reason) == (I.PARTIAL, ErrorCode.AGENT_NOT_ENABLED)


# -- Budget-a -----------------------------------------------------------------------------------


async def test_budget_a_short_budget_no_analysis(tmp_path: Path) -> None:
    """Cap 15000: each specialist may spend its 0.25 share (3750) and reports 3600, leaving
    15000 - 7200 = 7800 < NEXUS_MIN_ANALYSIS_TOKENS (8000)."""
    analysis = scripted([analysis_output])
    chosen = {
        SIG: scripted([sigint_output], usage=(3200, 400)),
        GEO: scripted([geoint_output], usage=(3200, 400)),
        ANA: analysis,
    }
    overrides = {"nexus_max_tokens_per_investigation": 15000}
    async with stack(tmp_path, providers=chosen, settings_overrides=overrides) as s:
        inv = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT)
        timeline = await statuses(s, inv.id)
        requests = s.task_requests(ANA)
        prompts = s.prompt_inputs(ANA)

    assert inv.tokens_used == 7200
    assert (inv.status, inv.status_reason) == (I.PARTIAL, ErrorCode.BUDGET_EXCEEDED)
    assert timeline == ["CREATED", "RUNNING", "PARTIAL"]
    assert sorted(t.agent_id for t in inv.tasks) == [GEO, SIG]  # no analysis task row
    assert requests == [] and prompts == []
    assert inv.assessment_id is None


# -- Review Focus 2: cancel while ANALYZING -----------------------------------------------------


async def test_cancel_during_analyzing(tmp_path: Path) -> None:
    gate = Gate()
    async with stack(tmp_path, providers=providers(analysis=scripted([gate]))) as s:
        inv_id = await create(s)
        await asyncio.wait_for(gate.entered.wait(), TIMEOUT)
        assert (await get(s, inv_id)).status is I.ANALYZING

        r = await s.client.post(f"/api/v1/investigations/{inv_id}/cancel")
        assert r.status_code == 200, r.text
        gate.release.set()  # a run the cancel failed to stop would now try to submit
        await asyncio.wait_for(s.runner(ANA).drain(), TIMEOUT)

        async def analysis_settled() -> bool:
            return task_of(await get(s, inv_id), ANA).status.is_terminal

        await wait_until(analysis_settled, TIMEOUT)
        inv = await get(s, inv_id)
        nodes = await assessment_nodes(s)

    assert inv.status is I.CANCELLED and inv.assessment_id is None
    assert task_of(inv, ANA).status is T.CANCELLED
    assert nodes == []  # no Assessment node anywhere in the Context Service graph


async def test_investigation_deadline_during_analyzing(tmp_path: Path) -> None:
    """Spec §11: the investigation deadline passes while ANALYZING. The analysis task is
    cancelled, the investigation ends PARTIAL(investigation_deadline) (a specialist COMPLETED)
    and no Assessment node is written, even when the blocked run is released afterwards."""
    gate = Gate()
    overrides = {"investigation_deadline_seconds": 5.0}
    chosen = providers(analysis=scripted([gate]))
    async with stack(tmp_path, providers=chosen, settings_overrides=overrides) as s:
        inv_id = await create(s)
        await asyncio.wait_for(gate.entered.wait(), TIMEOUT)
        assert (await get(s, inv_id)).status is I.ANALYZING

        async def ended() -> bool:
            return (await get(s, inv_id)).status.is_terminal

        await wait_until(ended, TIMEOUT)
        gate.release.set()  # a run the deadline failed to stop would now try to submit
        await asyncio.wait_for(s.runner(ANA).drain(), TIMEOUT)
        inv = await get(s, inv_id)
        timeline = await statuses(s, inv_id)
        nodes = await assessment_nodes(s)

    assert (inv.status, inv.status_reason) == (I.PARTIAL, ErrorCode.INVESTIGATION_DEADLINE)
    assert timeline == ["CREATED", "RUNNING", "ANALYZING", "PARTIAL"]
    assert task_of(inv, ANA).status is T.CANCELLED
    assert inv.assessment_id is None
    assert nodes == []  # no Assessment node anywhere in the Context Service graph


# -- Review Focus 5: analysis restart, single assessment ----------------------------------------


async def test_analysis_restart_single_assessment(tmp_path: Path) -> None:
    """Attempt 1 is in flight when the analysis agent restarts: its boot sweep reports
    FAILED(agent_restarted), the orchestrator re-dispatches attempt 2 (same task id), and exactly
    one assessment is stored."""
    gate = Gate()  # attempt 1 never returns; the restart cancels it
    analysis = scripted([gate, analysis_output])
    async with stack(tmp_path, providers=providers(analysis=analysis)) as s:
        inv_id = await create(s)
        await asyncio.wait_for(gate.entered.wait(), TIMEOUT)
        await s.restart(ANA)
        inv = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT, investigation_id=inv_id)
        requests = s.task_requests(ANA)
        nodes = await assessment_nodes(s)
        timeline = await s.client.get(
            f"/api/v1/investigations/{inv_id}/timeline", params={"limit": 100}
        )

    assert [(r.task_id, r.attempt) for r in requests] == [
        (requests[0].task_id, 1),
        (requests[0].task_id, 2),
    ]
    assert inv.status is I.COMPLETED
    assert task_of(inv, ANA).attempt == 2
    assert [(n["id"], n["attempt"]) for n in nodes] == [(inv.assessment_id, 2)]
    analysis_events = [
        (e["payload"]["attempt"], e["payload"]["to_state"], e["payload"].get("reason"))
        for e in timeline.json()["items"]
        if e["type"] == "task.status_changed" and e["payload"]["agent_id"] == ANA.value
    ]
    assert (1, T.FAILED.value, ErrorCode.AGENT_RESTARTED.value) in analysis_events


# -- Grant-a ------------------------------------------------------------------------------------


async def test_grant_a_cross_investigation_404(tmp_path: Path) -> None:
    """An analysis-token read of investigation B with the grant of A's analysis task: 404, plus a
    DENIED audit naming B. Nothing is returned (no receipt edge for that read)."""
    async with stack(tmp_path, providers=providers()) as s:
        first = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT)
        second = await run_investigation(s, SCENARIO, timeout_s=TIMEOUT)
        [grant_a, _] = s.task_requests(ANA)
        assert grant_a.investigation_id == first.id and grant_a.task_grant

        r = await s.cs.get(
            f"/v1/investigations/{second.id}/context",
            headers={
                "Authorization": f"Bearer {TOKENS[ANA.value]}",
                TASK_ID_HEADER: grant_a.task_id,
                TASK_GRANT_HEADER: grant_a.task_grant,
            },
        )
        denied = await s.graph(
            "MATCH (a:AuditEvent {authz: 'DENIED'}) "
            "RETURN a.caller AS caller, a.operation AS operation, a.target_id AS target",
        )
        receipts = await s.graph(
            "MATCH (a:AuditEvent {caller: 'analysis-agent', task_id: $task})-[:RETURNED]->"
            "(f:Finding)<-[:CONTAINS]-(:Investigation {id: $inv}) RETURN count(f) AS c",
            {"task": grant_a.task_id, "inv": second.id},
        )

    assert first.status is I.COMPLETED and second.status is I.COMPLETED
    assert r.status_code == 404, r.text
    assert denied == [
        {"caller": "analysis-agent", "operation": "investigations.context", "target": second.id}
    ]
    assert receipts == [{"c": 0}]
