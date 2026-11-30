"""S4b orchestrator ``ANALYZING`` step (FR-310..314, FR-350): one analysis task per investigation,
dispatched with ``missing_sources`` and a signed grant, and the FR-311 terminal rule.

Two levels:

- **Unit**: ``advance_to_analysis`` against a real SQLite store (``Database`` + ``Repository``),
  with the specialist rows written directly. The concurrency test runs two advances at once with
  ``asyncio.gather`` over the same store.
- **In process**: the real orchestrator against three ``FakeAgent`` doubles (SIGINT, GEOINT,
  Analysis) behind one host-routing transport. The doubles check what we send; they are not the
  real agents.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta

import aiosqlite
import pytest
from orch_testkit import (
    SCENARIO,
    SCENARIOS_DIR,
    FakeAgent,
    FakeClock,
    FakeContextService,
    Router,
    S,
    parked,
    pump,
    running,
    runtime,
    wait_until,
)
from pydantic import ValidationError

from nexus_contracts.a2a.task import TaskRequest
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.api.states import InvestigationStatus as I
from nexus_contracts.api.states import OrchestratorTaskState as T
from nexus_contracts.common import AgentId, Classification
from nexus_contracts.scenario.loader import load_manifest
from nexus_orchestrator.clock import Clock
from nexus_orchestrator.ids import iso, new_investigation_id, new_task_id, utcnow
from nexus_orchestrator.main import create_app as create_orchestrator
from nexus_orchestrator.pubsub import TimelineBroker
from nexus_orchestrator.state.db import Database
from nexus_orchestrator.state.repository import Repository, TaskRecord
from nexus_orchestrator.workflow import terminal
from nexus_orchestrator.workflow.analysis import AnalysisAdvance, advance_to_analysis
from nexus_shared.task_grant import verify
from nexus_shared.telemetry import build_tracer_provider

SIG, GEO, ANA = AgentId.SIGINT, AgentId.GEOINT, AgentId.ANALYSIS
SECRET = "nexus-dev-task-grant-secret-not-for-prod"
URLS = {
    "sigint-agent": "http://sigint.test",
    "geoint-agent": "http://geoint.test",
    "analysis-agent": "http://analysis.test",
}
ALL_AGENTS = "sigint-agent,geoint-agent,analysis-agent"
ANALYSIS_ON = {
    "nexus_enabled_agents": ALL_AGENTS,
    "nexus_agent_urls": URLS,
    "task_grant_secret": SECRET,
}
CAP = 60000
MANIFEST = load_manifest(SCENARIOS_DIR / SCENARIO)
ASSESSMENT_ID = "asm_01TESTASSESSMENT"


# -- helpers ----------------------------------------------------------------------------------


@pytest.fixture
async def store(tmp_path) -> AsyncIterator[tuple[Database, Repository]]:
    db = Database(tmp_path / "unit.sqlite")
    await db.open()
    try:
        yield db, Repository(db, TimelineBroker())
    finally:
        await db.close()


async def seed(
    db: Database,
    repo: Repository,
    now: datetime,
    states: dict[AgentId, tuple[T, str | None]],
    *,
    tokens_used: int = 0,
    updated_at: datetime | None = None,
) -> str:
    """A RUNNING investigation with one specialist row per entry of ``states``."""
    inv_id = new_investigation_id()
    async with db.transaction() as tx:
        await repo.insert_investigation(
            tx,
            investigation_id=inv_id,
            scenario_id=SCENARIO,
            objective="objective",
            token_budget=CAP,
            deadline=now + timedelta(seconds=600),
            trace_context_json=None,
            now=now,
        )
        await repo.transition_investigation(tx, inv_id, I.RUNNING, now=now)
        for agent, (state, reason) in states.items():
            task_id = new_task_id()
            await repo.insert_task(
                tx,
                task_id=task_id,
                investigation_id=inv_id,
                agent_id=agent,
                task_type="t",
                deadline=now + timedelta(seconds=180),
                token_reservation=15000,
                now=now,
            )
            await tx.execute(
                "UPDATE tasks SET status = ?, status_reason = ?, updated_at = ? WHERE id = ?",
                (state.value, reason, iso(updated_at or now), task_id),
            )
        await tx.execute(
            "UPDATE investigations SET tokens_used = ? WHERE id = ?", (tokens_used, inv_id)
        )
    return inv_id


async def advance(db, repo, settings, clock: Clock, inv_id: str) -> AnalysisAdvance:
    return await advance_to_analysis(repo, db, settings, clock, inv_id, MANIFEST)


async def analysis_rows(repo: Repository, inv_id: str) -> list[TaskRecord]:
    return [t for t in await repo.task_records(inv_id) if t.agent_id is ANA]


async def status_events(repo: Repository, inv_id: str) -> list[dict]:
    return [
        e.payload
        for e in await repo.events_after(inv_id, 0, 100)
        if e.type == "investigation.status_changed"
    ]


def three_agents(
    make_settings,
    exporter,
    sig: FakeAgent,
    geo: FakeAgent,
    ana: FakeAgent,
    *,
    clock: Clock | None = None,
    **overrides: object,
):
    router = Router({"sigint.test": sig, "geoint.test": geo, "analysis.test": ana})
    settings = make_settings(**{**ANALYSIS_ON, **overrides})
    return create_orchestrator(
        settings,
        FakeContextService().transport,
        agent_transport=router,
        tracer_provider=build_tracer_provider(settings, exporter),
        clock=clock,
    )


async def create(client) -> str:
    resp = await client.post("/api/v1/investigations", json={"scenario_id": SCENARIO})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def ended(app, inv_id: str) -> Callable[[], Awaitable[bool]]:
    async def check() -> bool:
        inv = await runtime(app).repo.get_investigation(inv_id)
        return inv is not None and inv.status.is_terminal

    return check


def analysis_in(app, inv_id: str, *states: T) -> Callable[[], Awaitable[bool]]:
    async def check() -> bool:
        rows = await analysis_rows(runtime(app).repo, inv_id)
        return bool(rows) and rows[0].status in states

    return check


def submits(agent: FakeAgent, n: int) -> Callable[[], Awaitable[bool]]:
    async def check() -> bool:
        return len(agent.submits) >= n

    return check


def specialists_done() -> tuple[FakeAgent, FakeAgent]:
    return (
        FakeAgent(SIG, script=[S.WORKING, S.COMPLETED]),
        FakeAgent(GEO, script=[S.WORKING, S.COMPLETED]),
    )


def grant_exp(request: TaskRequest) -> datetime:
    assert request.task_grant is not None
    grant = verify(SECRET.encode(), request.task_grant, now=request.deadline)
    assert grant.task_id == request.task_id
    assert grant.investigation_id == request.investigation_id
    return grant.exp


# -- creation ---------------------------------------------------------------------------------


async def test_begin_creates_specialist_rows_only(make_settings, exporter) -> None:
    sig, geo = FakeAgent(SIG), FakeAgent(GEO)
    sig.hold = geo.hold = True
    ana = FakeAgent(ANA)
    app = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(app) as client:
        inv_id = await create(client)
        tasks = await runtime(app).repo.task_records(inv_id)
        events = await status_events(runtime(app).repo, inv_id)

    assert sorted(t.agent_id for t in tasks) == sorted([SIG, GEO])
    running_event = next(e for e in events if e["to_status"] == "RUNNING")
    assert running_event["skipped_agents"] == []  # analysis is enabled, just not yet created
    assert ana.submits == []


# -- advance_to_analysis (unit) ---------------------------------------------------------------


async def test_advance_starts_analysis_after_specialists(store, make_settings) -> None:
    db, repo = store
    now = utcnow()
    clock = FakeClock(now)
    inv_id = await seed(db, repo, now, {SIG: (T.COMPLETED, None), GEO: (T.COMPLETED, None)})

    outcome = await advance(db, repo, make_settings(**ANALYSIS_ON), clock, inv_id)

    assert outcome is AnalysisAdvance.STARTED
    [row] = await analysis_rows(repo, inv_id)
    assert row.status is T.PENDING and row.attempt == 1
    assert row.task_type == "assess_findings"
    assert row.deadline == now + timedelta(seconds=240)  # min(now + 240 s, now + 600 s)
    inv = await repo.investigation_record(inv_id)
    assert inv is not None and inv.status is I.ANALYZING
    [event] = [e for e in await status_events(repo, inv_id) if e["to_status"] == "ANALYZING"]
    assert event["from_status"] == "RUNNING"
    task_events = [
        e.payload
        for e in await repo.events_after(inv_id, 0, 100)
        if e.type == "task.status_changed" and e.payload["task_id"] == row.id
    ]
    assert [(e["from_state"], e["to_state"]) for e in task_events] == [(None, "PENDING")]


async def test_advance_deadline_capped_by_investigation_deadline(store, make_settings) -> None:
    db, repo = store
    start = utcnow()
    inv_id = await seed(db, repo, start, {SIG: (T.COMPLETED, None)})
    clock = FakeClock(start + timedelta(seconds=500))  # 100 s of the investigation left

    assert await advance(db, repo, make_settings(**ANALYSIS_ON), clock, inv_id) is (
        AnalysisAdvance.STARTED
    )
    [row] = await analysis_rows(repo, inv_id)
    assert row.deadline == start + timedelta(seconds=600)


@pytest.mark.parametrize("past", [0, 1])
async def test_advance_not_ready_once_investigation_deadline_passed(
    store, make_settings, past: int
) -> None:
    """M1: a tick that reaches the advance after the investigation deadline (at or past it) must
    not create an analysis row or an ANALYZING event; the deadline step ends the investigation."""
    db, repo = store
    start = utcnow()
    inv_id = await seed(db, repo, start, {SIG: (T.COMPLETED, None), GEO: (T.COMPLETED, None)})
    clock = FakeClock(start + timedelta(seconds=600 + past))

    assert await advance(db, repo, make_settings(**ANALYSIS_ON), clock, inv_id) is (
        AnalysisAdvance.NOT_READY
    )
    assert await analysis_rows(repo, inv_id) == []
    inv = await repo.investigation_record(inv_id)
    assert inv is not None and inv.status is I.RUNNING
    assert [e for e in await status_events(repo, inv_id) if e["to_status"] == "ANALYZING"] == []


async def test_advance_concurrent_creates_one_row(store, make_settings) -> None:
    """Review Focus 1: two advances racing on the same store create exactly one analysis row."""
    db, repo = store
    now = utcnow()
    clock = FakeClock(now)
    settings = make_settings(**ANALYSIS_ON)
    inv_id = await seed(db, repo, now, {SIG: (T.COMPLETED, None), GEO: (T.FAILED, "x")})

    results = await asyncio.gather(
        advance(db, repo, settings, clock, inv_id),
        advance(db, repo, settings, clock, inv_id),
        advance(db, repo, settings, clock, inv_id),
    )

    assert sorted(results) == sorted(
        [AnalysisAdvance.STARTED, AnalysisAdvance.ALREADY, AnalysisAdvance.ALREADY]
    )
    assert len(await analysis_rows(repo, inv_id)) == 1
    to_analyzing = [e for e in await status_events(repo, inv_id) if e["to_status"] == "ANALYZING"]
    assert len(to_analyzing) == 1


async def test_store_refuses_a_second_analysis_row(store) -> None:
    """Belt and braces under Review Focus 1: the schema itself allows one analysis row."""
    db, repo = store
    now = utcnow()
    inv_id = await seed(db, repo, now, {ANA: (T.PENDING, None)})
    with pytest.raises(aiosqlite.IntegrityError):
        async with db.transaction() as tx:
            await repo.insert_task(
                tx,
                task_id=new_task_id(),
                investigation_id=inv_id,
                agent_id=ANA,
                task_type="assess_findings",
                deadline=now,
                token_reservation=1,
                now=now,
            )
    assert len(await analysis_rows(repo, inv_id)) == 1


@pytest.mark.parametrize(
    "states",
    [
        {SIG: (T.COMPLETED, None), GEO: (T.RUNNING, None)},  # a specialist still open
        {SIG: (T.COMPLETED, None), GEO: (T.PENDING, None)},
        {SIG: (T.FAILED, "llm_unavailable"), GEO: (T.FAILED, "schema_invalid")},  # none done
        # GEOINT timed out a moment ago: its re-dispatch window is open (FR-121a)
        {SIG: (T.COMPLETED, None), GEO: (T.TIMED_OUT, "deadline_exceeded")},
    ],
)
async def test_advance_not_ready(store, make_settings, states) -> None:
    db, repo = store
    now = utcnow()
    inv_id = await seed(db, repo, now, states)

    outcome = await advance(db, repo, make_settings(**ANALYSIS_ON), FakeClock(now), inv_id)

    assert outcome is AnalysisAdvance.NOT_READY
    assert await analysis_rows(repo, inv_id) == []
    inv = await repo.investigation_record(inv_id)
    assert inv is not None and inv.status is I.RUNNING


async def test_advance_not_ready_when_analysis_not_enabled(store, make_settings) -> None:
    db, repo = store
    now = utcnow()
    inv_id = await seed(db, repo, now, {SIG: (T.COMPLETED, None)})

    outcome = await advance(db, repo, make_settings(), FakeClock(now), inv_id)  # S3 settings

    assert outcome is AnalysisAdvance.NOT_READY
    assert await analysis_rows(repo, inv_id) == []


async def test_budget_short_goes_partial_without_analyzing(store, make_settings) -> None:
    """Budget-a (FR-310, §8.5): 5000 left of 60000 is under the 8000 minimum."""
    db, repo = store
    now = utcnow()
    inv_id = await seed(db, repo, now, {SIG: (T.COMPLETED, None)}, tokens_used=55000)

    outcome = await advance(db, repo, make_settings(**ANALYSIS_ON), FakeClock(now), inv_id)

    assert outcome is AnalysisAdvance.BUDGET_SHORT
    assert await analysis_rows(repo, inv_id) == []
    inv = await repo.get_investigation(inv_id)
    assert inv is not None and (inv.status, inv.status_reason) == (
        I.PARTIAL,
        ErrorCode.BUDGET_EXCEEDED,
    )
    # the seed writes no CREATED event: RUNNING, then straight to PARTIAL, never ANALYZING
    assert [e["to_status"] for e in await status_events(repo, inv_id)] == ["RUNNING", "PARTIAL"]


async def test_budget_exactly_the_minimum_is_enough(store, make_settings) -> None:
    db, repo = store
    now = utcnow()
    inv_id = await seed(db, repo, now, {SIG: (T.COMPLETED, None)}, tokens_used=CAP - 8000)

    outcome = await advance(db, repo, make_settings(**ANALYSIS_ON), FakeClock(now), inv_id)

    assert outcome is AnalysisAdvance.STARTED
    [row] = await analysis_rows(repo, inv_id)
    assert row.token_reservation == 8000


async def test_analysis_budget_is_cap_minus_used(store, make_settings) -> None:
    """§8.5 / ADR-008 F5: analysis gets everything not yet spent, not its 0.5 token_share."""
    db, repo = store
    now = utcnow()
    inv_id = await seed(
        db, repo, now, {SIG: (T.COMPLETED, None), GEO: (T.COMPLETED, None)}, tokens_used=12345
    )

    await advance(db, repo, make_settings(**ANALYSIS_ON), FakeClock(now), inv_id)

    [row] = await analysis_rows(repo, inv_id)
    assert row.token_reservation == CAP - 12345


async def test_advance_after_a_cancel_does_nothing(store, make_settings) -> None:
    db, repo = store
    now = utcnow()
    inv_id = await seed(db, repo, now, {SIG: (T.COMPLETED, None)})
    async with db.transaction() as tx:
        await repo.transition_investigation(tx, inv_id, I.CANCELLED, now=now)

    outcome = await advance(db, repo, make_settings(**ANALYSIS_ON), FakeClock(now), inv_id)

    assert outcome is AnalysisAdvance.NOT_READY
    assert await analysis_rows(repo, inv_id) == []


# -- in process: dispatch, request, grant -----------------------------------------------------


async def test_request_carries_missing_sources_and_valid_grant(make_settings, exporter) -> None:
    sig = FakeAgent(SIG, script=[S.WORKING, S.COMPLETED], usage=(1000, 200))
    geo = FakeAgent(GEO, script=[S.FAILED], fail_code=ErrorCode.LLM_UNAVAILABLE, usage=(300, 0))
    ana = FakeAgent(ANA, script=[S.WORKING, S.COMPLETED])
    ana.assessment_id = ASSESSMENT_ID
    app = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(app) as client:
        inv_id = await create(client)
        await wait_until(ended(app, inv_id))
        [row] = await analysis_rows(runtime(app).repo, inv_id)
        inv = await runtime(app).repo.get_investigation(inv_id)

    code, request, _ = ana.submits[0]
    assert code == 202
    assert request.task_id == row.id and request.attempt == 1
    assert request.task_type == "assess_findings"
    assert request.missing_sources == [GEO]
    assert request.input_refs == []
    assert request.classification_ceiling is Classification.DEMO_MID
    assert request.token_budget == CAP - 1500 == row.token_reservation
    assert request.deadline == row.deadline
    assert request.contract_version == "1.1"
    assert grant_exp(request) == row.deadline + timedelta(seconds=60)
    # FR-311: analysis COMPLETED with a specialist missing -> PARTIAL(<its reason>)
    assert inv is not None and (inv.status, inv.status_reason) == (
        I.PARTIAL,
        ErrorCode.LLM_UNAVAILABLE,
    )
    assert inv.assessment_id == ASSESSMENT_ID
    # specialists carry no grant and no missing sources (unchanged)
    for agent in (sig, geo):
        assert agent.submits[0][1].task_grant is None
        assert agent.submits[0][1].missing_sources == []


async def test_happy_path_ends_completed(make_settings, exporter) -> None:
    sig, geo = specialists_done()
    ana = FakeAgent(ANA, script=[S.WORKING, S.COMPLETED])
    ana.assessment_id = ASSESSMENT_ID
    app = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(app) as client:
        inv_id = await create(client)
        await wait_until(ended(app, inv_id))
        inv = await runtime(app).repo.get_investigation(inv_id)
        events = await status_events(runtime(app).repo, inv_id)

    assert inv is not None and (inv.status, inv.status_reason) == (I.COMPLETED, None)
    assert inv.assessment_id == ASSESSMENT_ID
    assert [e["to_status"] for e in events] == ["CREATED", "RUNNING", "ANALYZING", "COMPLETED"]
    assert len(ana.submits) == 1 and ana.submits[0][1].missing_sources == []


async def test_analysis_failed_budget_exceeded_partial(make_settings, exporter) -> None:
    """FR-314: analysis FAILED(budget_exceeded) ends ANALYZING -> PARTIAL(budget_exceeded)."""
    sig, geo = specialists_done()
    ana = FakeAgent(ANA, script=[S.WORKING, S.FAILED], fail_code=ErrorCode.BUDGET_EXCEEDED)
    app = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(app) as client:
        inv_id = await create(client)
        await wait_until(ended(app, inv_id))
        inv = await runtime(app).repo.get_investigation(inv_id)
        events = await status_events(runtime(app).repo, inv_id)

    assert inv is not None and (inv.status, inv.status_reason) == (
        I.PARTIAL,
        ErrorCode.BUDGET_EXCEEDED,
    )
    assert inv.assessment_id is None
    assert [(e["from_status"], e["to_status"]) for e in events][-1] == ("ANALYZING", "PARTIAL")
    assert len(ana.submits) == 1  # budget_exceeded is not re-dispatchable


async def test_budget_short_in_process_never_dispatches_analysis(make_settings, exporter) -> None:
    sig = FakeAgent(SIG, script=[S.COMPLETED], usage=(50000, 5000))
    geo = FakeAgent(GEO, script=[S.COMPLETED], usage=(0, 0))
    ana = FakeAgent(ANA)
    app = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(app) as client:
        inv_id = await create(client)
        await wait_until(ended(app, inv_id))
        inv = await runtime(app).repo.get_investigation(inv_id)
        rows = await analysis_rows(runtime(app).repo, inv_id)

    assert inv is not None and (inv.status, inv.status_reason) == (
        I.PARTIAL,
        ErrorCode.BUDGET_EXCEEDED,
    )
    assert rows == [] and ana.submits == []


async def test_no_specialist_completed_fails_without_analysis(make_settings, exporter) -> None:
    sig = FakeAgent(SIG, script=[S.FAILED], fail_code=ErrorCode.LLM_UNAVAILABLE)
    geo = FakeAgent(GEO, script=[S.FAILED], fail_code=ErrorCode.SCHEMA_INVALID)
    ana = FakeAgent(ANA)
    app = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(app) as client:
        inv_id = await create(client)
        await wait_until(ended(app, inv_id))
        inv = await runtime(app).repo.get_investigation(inv_id)

    assert inv is not None and (inv.status, inv.status_reason) == (
        I.FAILED,
        ErrorCode.LLM_UNAVAILABLE,
    )
    assert ana.submits == []


async def test_redispatch_gets_fresh_grant(make_settings, exporter) -> None:
    """Review Focus 5: attempt 2 keeps the task id, gets a fresh deadline and a fresh grant whose
    ``exp`` is the new deadline + 60 s; its budget is attempt 1's reservation minus its usage."""
    clock = FakeClock(utcnow())
    sig = FakeAgent(SIG, script=[S.COMPLETED], usage=(1000, 0))
    geo = FakeAgent(GEO, script=[S.COMPLETED], usage=(1000, 0))
    ana = FakeAgent(ANA, script=[S.WORKING])  # never answers: attempt 1 times out
    app = three_agents(
        make_settings, exporter, sig, geo, ana, clock=clock, poll_interval_seconds=1.0
    )
    async with running(app) as client:
        inv_id = await create(client)
        await pump(clock, analysis_in(app, inv_id, T.RUNNING))
        await parked(clock)
        [first] = await analysis_rows(runtime(app).repo, inv_id)
        clock.advance(240)
        await pump(clock, submits(ana, 2))
        [second] = await analysis_rows(runtime(app).repo, inv_id)
        inv = await runtime(app).repo.investigation_record(inv_id)

    one, two = ana.submits[0][1], ana.submits[1][1]
    assert inv is not None and inv.status is I.ANALYZING
    assert two.task_id == one.task_id == first.id == second.id
    assert (one.attempt, two.attempt) == (1, 2) and second.attempt == 2
    assert two.deadline == second.deadline > first.deadline
    # fresh: now + 240 s, where "now" is the re-dispatch moment: after attempt 1's deadline and no
    # later than the row's last write (the ack may land a poll tick later); inv deadline not hit
    window = timedelta(seconds=240)
    assert first.deadline + window <= two.deadline <= second.updated_at + window < inv.deadline
    assert grant_exp(one) == first.deadline + timedelta(seconds=60)
    assert grant_exp(two) == second.deadline + timedelta(seconds=60)
    assert two.task_grant != one.task_grant
    assert two.token_budget == first.token_reservation  # attempt 1 reported no usage
    assert two.missing_sources == one.missing_sources == []


async def test_resume_with_analyzing_does_not_duplicate(make_settings, exporter) -> None:
    """FR-313: a restart while ANALYZING resumes the driver; it never creates a second analysis
    row and re-POSTs nothing new (the dispatched task is polled to completion)."""
    sig, geo = specialists_done()
    ana = FakeAgent(ANA, script=[S.WORKING, S.COMPLETED])
    ana.hold = True  # acknowledged, then held at SUBMITTED across the restart
    first = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(first) as client:
        inv_id = await create(client)
        await wait_until(analysis_in(first, inv_id, T.DISPATCHED))
        [before] = await analysis_rows(runtime(first).repo, inv_id)

    ana.hold = False
    second = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(second):
        await wait_until(ended(second, inv_id))
        rt = runtime(second)
        again = await advance_to_analysis(rt.repo, rt.db, rt.settings, rt.clock, inv_id, MANIFEST)
        rows = await analysis_rows(rt.repo, inv_id)
        inv = await rt.repo.get_investigation(inv_id)
        events = await status_events(rt.repo, inv_id)

    assert again is AnalysisAdvance.ALREADY
    assert [r.id for r in rows] == [before.id] and rows[0].attempt == 1
    assert {request.task_id for _, request, _ in ana.submits} == {before.id}
    assert len(ana.submits) == 1  # DISPATCHED is polled on resume, never re-POSTed
    assert inv is not None and inv.status is I.COMPLETED
    assert [e["to_status"] for e in events].count("ANALYZING") == 1


async def test_resume_reposts_pending_analysis_byte_identical(make_settings, exporter) -> None:
    """FR-313: an analysis task still PENDING at the restart is re-POSTed with the same attempt
    and the same grant (recomputed from the stored deadline), so the agent dedups it."""
    sig, geo = specialists_done()
    ana = FakeAgent(ANA, script=[S.WORKING, S.COMPLETED])
    ana.lose_response = True  # the first POST lands at the agent, its answer is lost
    first = three_agents(make_settings, exporter, sig, geo, ana, dispatch_max_retries=0)
    async with running(first) as client:
        inv_id = await create(client)
        await wait_until(submits(ana, 1))
        await wait_until(analysis_in(first, inv_id, T.PENDING))

    ana.lose_response = False
    second = three_agents(make_settings, exporter, sig, geo, ana)
    async with running(second):
        await wait_until(ended(second, inv_id))
        inv = await runtime(second).repo.get_investigation(inv_id)

    codes = ana.statuses()
    assert codes[0] == 202 and 200 in codes[1:] and 409 not in codes  # duplicate, not conflict
    assert len({request.task_grant for _, request, _ in ana.submits}) == 1
    assert inv is not None and inv.status is I.COMPLETED


# -- terminal rule (FR-311) -------------------------------------------------------------------


def o(agent: AgentId, state: T, reason: str | None = None, retry_open: bool = False):
    return terminal.TaskOutcome(agent, state, reason, retry_open)


C = T.COMPLETED


@pytest.mark.parametrize(
    ("tasks", "expected"),
    [
        # analysis COMPLETED, every specialist COMPLETED -> COMPLETED
        ([o(SIG, C), o(GEO, C), o(ANA, C)], (I.COMPLETED, None)),
        ([o(SIG, C), o(ANA, C)], (I.COMPLETED, None)),
        # analysis COMPLETED, a specialist missing -> PARTIAL(<first missing reason>)
        (
            [o(SIG, C), o(GEO, T.FAILED, "llm_unavailable"), o(ANA, C)],
            (I.PARTIAL, ErrorCode.LLM_UNAVAILABLE),
        ),
        (
            [o(SIG, T.TIMED_OUT, "deadline_exceeded"), o(GEO, C), o(ANA, C)],
            (I.PARTIAL, ErrorCode.DEADLINE_EXCEEDED),
        ),
        # analysis terminal, not COMPLETED, no re-dispatch left -> PARTIAL(<analysis reason>)
        (
            [o(SIG, C), o(GEO, C), o(ANA, T.FAILED, "no_findings")],
            (I.PARTIAL, ErrorCode.NO_FINDINGS),
        ),
        (
            [o(SIG, C), o(GEO, T.FAILED, "llm_unavailable"), o(ANA, T.FAILED, "budget_exceeded")],
            (I.PARTIAL, ErrorCode.BUDGET_EXCEEDED),
        ),
        (
            [o(SIG, C), o(GEO, C), o(ANA, T.TIMED_OUT, "deadline_exceeded")],
            (I.PARTIAL, ErrorCode.DEADLINE_EXCEEDED),
        ),
        ([o(SIG, C), o(ANA, T.TIMED_OUT)], (I.PARTIAL, ErrorCode.DEADLINE_EXCEEDED)),
        (
            [o(SIG, C), o(ANA, T.CANCELLED, "investigation_deadline")],
            (I.PARTIAL, ErrorCode.INVESTIGATION_DEADLINE),
        ),
        # not decided yet
        ([o(SIG, C), o(GEO, C), o(ANA, T.RUNNING)], None),
        ([o(SIG, C), o(ANA, T.PENDING)], None),
        ([o(SIG, C), o(ANA, T.TIMED_OUT, "deadline_exceeded", retry_open=True)], None),
        ([o(SIG, C), o(ANA, T.FAILED, "agent_restarted", retry_open=True)], None),
        # specialists done, >= 1 COMPLETED, no analysis row yet: the analysis phase decides
        ([o(SIG, C), o(GEO, C)], None),
        ([o(SIG, C), o(GEO, T.FAILED, "llm_unavailable")], None),
        # the S3 rules still hold when no specialist COMPLETED
        (
            [o(SIG, T.FAILED, "llm_unavailable"), o(GEO, T.TIMED_OUT)],
            (I.FAILED, ErrorCode.LLM_UNAVAILABLE),
        ),
        ([], (I.FAILED, ErrorCode.AGENT_NOT_ENABLED)),
    ],
)
def test_terminal_matrix(tasks, expected) -> None:
    decision = terminal.decide(tasks, [], analysis_enabled=True)
    if expected is None:
        assert decision is None
    else:
        assert decision == terminal.TerminalDecision(*expected)


def test_terminal_without_analysis_keeps_s3_rule() -> None:
    """``agent_not_enabled`` only when the analysis agent isn't enabled."""
    done = [o(SIG, C), o(GEO, C)]
    assert terminal.decide(done, [ANA]) == terminal.TerminalDecision(
        I.PARTIAL, ErrorCode.AGENT_NOT_ENABLED
    )
    assert terminal.decide(done, [], analysis_enabled=True) is None


# -- settings ---------------------------------------------------------------------------------


def test_settings_require_grant_secret_when_analysis_enabled(make_settings) -> None:
    on = {"nexus_enabled_agents": ALL_AGENTS, "nexus_agent_urls": URLS}
    with pytest.raises(ValidationError) as err:
        make_settings(**on)
    assert "NEXUS_TASK_GRANT_SECRET" in str(err.value)
    with pytest.raises(ValidationError):
        make_settings(**on, task_grant_secret="x" * 31)  # one short of the 32-char floor
    settings = make_settings(**on, task_grant_secret=SECRET)
    assert settings.task_grant_secret is not None
    assert settings.task_grant_secret.get_secret_value() == SECRET
    assert SECRET not in repr(settings)
    assert settings.analysis_deadline_seconds == 240
    # without the analysis agent the secret is optional (S3 deployments keep starting)
    assert make_settings().task_grant_secret is None


def test_settings_read_grant_secret_from_env(make_settings, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_TASK_GRANT_SECRET", SECRET)
    settings = make_settings(nexus_enabled_agents=ALL_AGENTS, nexus_agent_urls=URLS)
    assert settings.task_grant_secret is not None
    assert settings.task_grant_secret.get_secret_value() == SECRET


# -- never-enabled template specialists count as missing (fix round 1) -------------------------


def test_terminal_counts_never_enabled_specialist_as_missing() -> None:
    """FR-311: GEOINT is in the template but was never enabled, so it has no row. Analysis
    COMPLETED with it missing -> PARTIAL(agent_not_enabled), not COMPLETED. A skipped
    ``analysis-agent`` (as ``skipped_agents`` reports while RUNNING) is never a missing source."""
    tasks = [o(SIG, C), o(ANA, C)]
    expected = terminal.TerminalDecision(I.PARTIAL, ErrorCode.AGENT_NOT_ENABLED)
    assert terminal.decide(tasks, [GEO], analysis_enabled=True) == expected
    assert terminal.decide(tasks, [GEO, ANA], analysis_enabled=True) == expected
    assert terminal.decide(tasks, [ANA], analysis_enabled=True) == terminal.TerminalDecision(
        I.COMPLETED, None
    )


def test_missing_specialists_template_order_with_reasons() -> None:
    """One helper for dispatch (``missing_sources``) and the terminal rule: template specialists
    minus COMPLETED rows, in template order; no row -> ``agent_not_enabled``."""
    rows = [o(SIG, T.FAILED, "llm_unavailable")]
    assert terminal.missing_specialists([GEO, SIG, ANA], rows) == [
        (GEO, ErrorCode.AGENT_NOT_ENABLED),
        (SIG, ErrorCode.LLM_UNAVAILABLE),
    ]
    assert terminal.missing_specialists([SIG, GEO, ANA], [o(SIG, C), o(GEO, C)]) == []
    assert terminal.missing_specialists([SIG, GEO, ANA], [o(SIG, C), o(GEO, T.TIMED_OUT)]) == [
        (GEO, ErrorCode.DEADLINE_EXCEEDED)
    ]


async def test_geoint_not_enabled_is_a_missing_source(make_settings, exporter) -> None:
    """In process, GEOINT in the template but not enabled: the analysis request lists it in
    ``missing_sources`` and analysis COMPLETED ends PARTIAL(agent_not_enabled)."""
    sig = FakeAgent(SIG, script=[S.WORKING, S.COMPLETED])
    geo = FakeAgent(GEO)
    ana = FakeAgent(ANA, script=[S.WORKING, S.COMPLETED])
    app = three_agents(
        make_settings,
        exporter,
        sig,
        geo,
        ana,
        nexus_enabled_agents="sigint-agent,analysis-agent",
        nexus_agent_urls={k: v for k, v in URLS.items() if k != GEO},
    )
    async with running(app) as client:
        inv_id = await create(client)
        await wait_until(ended(app, inv_id))
        inv = await runtime(app).repo.get_investigation(inv_id)

    assert geo.submits == []
    [(code, request, _)] = ana.submits
    assert code == 202 and request.missing_sources == [GEO]
    assert inv is not None and (inv.status, inv.status_reason) == (
        I.PARTIAL,
        ErrorCode.AGENT_NOT_ENABLED,
    )
