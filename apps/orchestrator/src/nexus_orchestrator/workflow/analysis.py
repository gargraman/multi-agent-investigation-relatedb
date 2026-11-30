"""The ``RUNNING → ANALYZING`` step (S4b FR-310, FR-310a, FR-314; main spec §8.1 step 11, §8.5).

Plain version: the specialists work first. Once every specialist task is final (terminal, and no
re-dispatch window open), and at least one of them COMPLETED, the investigation either

- has enough token budget left: one analysis task row is created (attempt 1, PENDING) and the
  investigation moves ``RUNNING → ANALYZING``. The driver then dispatches that row like any other
  PENDING task; or
- has too little left (``cap − tokens_used < NEXUS_MIN_ANALYSIS_TOKENS``): it ends
  ``RUNNING → PARTIAL(budget_exceeded)`` and never enters ANALYZING.

No specialist COMPLETED is not handled here: the terminal rule ends it FAILED (``terminal.py``).

**Exactly one analysis row (Review Focus 1).** The whole check-and-act runs in **one write
transaction**. ``Database.transaction`` is ``BEGIN IMMEDIATE`` on the single writer connection
behind an ``asyncio.Lock``, so two advances (two drivers after a restart, a resume racing a live
driver) are serialised: the second one re-reads the rows inside its own transaction, finds the
analysis row the first committed, and returns ``ALREADY``. The schema backs this with a partial
unique index (``ux_tasks_one_analysis`` in ``state/db.py``), so a second row cannot be written
even by a future caller that skips this function.

The analysis row's numbers (§8.5, ADR-008 F5):

- ``token_reservation = cap − tokens_used`` (everything not yet spent; ``token_share`` 0.5 is
  not used for analysis);
- ``deadline = min(now + analysis_deadline_seconds (240 s), investigation deadline)``.

``missing_sources`` and the task grant are not stored: ``dispatch.build_request`` derives both from
stored state on every send (the specialist rows and the task's deadline), so a re-POST is
byte-identical and a re-dispatch with a fresh deadline gets a fresh grant.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum

from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.api.states import InvestigationStatus, OrchestratorTaskState
from nexus_contracts.common import AgentId
from nexus_contracts.scenario.manifest import ScenarioManifest, TemplateTask
from nexus_orchestrator.clock import Clock
from nexus_orchestrator.ids import new_task_id
from nexus_orchestrator.settings import OrchestratorSettings
from nexus_orchestrator.state.db import Database
from nexus_orchestrator.state.repository import (
    Applied,
    InvestigationRecord,
    Repository,
    TaskRecord,
)
from nexus_orchestrator.workflow import budget, deadlines
from nexus_orchestrator.workflow.terminal import SPECIALISTS


class AnalysisAdvance(StrEnum):
    STARTED = "started"  # analysis row inserted, RUNNING → ANALYZING
    BUDGET_SHORT = "budget_short"  # RUNNING → PARTIAL(budget_exceeded), no analysis row
    NOT_READY = "not_ready"  # nothing to do (yet, or ever): see ``advance_to_analysis``
    ALREADY = "already"  # an analysis row exists: never a second one


def analysis_template(
    settings: OrchestratorSettings, manifest: ScenarioManifest | None
) -> TemplateTask | None:
    """The template's analysis task when the analysis agent is enabled, else None (S3 path)."""
    if manifest is None or AgentId.ANALYSIS not in settings.nexus_enabled_agents:
        return None
    return next((t for t in manifest.template.tasks if t.agent is AgentId.ANALYSIS), None)


def ready_for_analysis(
    inv: InvestigationRecord,
    tasks: Sequence[TaskRecord],
    settings: OrchestratorSettings,
    now: datetime,
    template: TemplateTask | None,
) -> bool:
    """FR-310's precondition: RUNNING, analysis enabled for this template, before the
    investigation deadline, no analysis row yet, every specialist row final (terminal, no
    re-dispatch window open) and ≥1 COMPLETED. The budget is not part of it: a short budget is
    the other branch of the same step. Past the deadline the deadline step (FR-123) ends the
    investigation; entering ANALYZING first would log a spurious event and row."""
    if inv.status is not InvestigationStatus.RUNNING or template is None:
        return False
    if now >= inv.deadline:
        return False
    if any(t.agent_id is AgentId.ANALYSIS for t in tasks):
        return False
    specialists = [t for t in tasks if t.agent_id in SPECIALISTS]
    if not specialists or any(
        not t.status.is_terminal or deadlines.retry_window_open(t, inv.deadline, now, settings)
        for t in specialists
    ):
        return False
    return any(t.status is OrchestratorTaskState.COMPLETED for t in specialists)


async def advance_to_analysis(
    repo: Repository,
    db: Database,
    settings: OrchestratorSettings,
    clock: Clock,
    investigation_id: str,
    manifest: ScenarioManifest | None,
) -> AnalysisAdvance:
    """FR-310, in one write transaction: everything is read and decided inside it. ``ALREADY``
    when an analysis row exists (whatever the status); ``NOT_READY`` when ``ready_for_analysis``
    says no (not RUNNING, analysis not enabled for this template, a specialist still open or
    re-dispatchable, or none COMPLETED: the terminal rule then ends it FAILED)."""
    template = analysis_template(settings, manifest)
    async with db.transaction() as tx:
        inv = await repo.tx_investigation_record(tx, investigation_id)
        if inv is None:
            return AnalysisAdvance.NOT_READY
        tasks = await repo.tx_task_records(tx, investigation_id)
        if any(t.agent_id is AgentId.ANALYSIS for t in tasks):
            return AnalysisAdvance.ALREADY
        now = clock.now()
        if template is None or not ready_for_analysis(inv, tasks, settings, now, template):
            return AnalysisAdvance.NOT_READY
        cap = settings.nexus_max_tokens_per_investigation
        if budget.analysis_budget_short(cap, inv.tokens_used, settings.min_analysis_tokens):
            await repo.transition_investigation(
                tx,
                investigation_id,
                InvestigationStatus.PARTIAL,
                now=now,
                reason=ErrorCode.BUDGET_EXCEEDED,
            )
            return AnalysisAdvance.BUDGET_SHORT
        applied = await repo.transition_investigation(
            tx, investigation_id, InvestigationStatus.ANALYZING, now=now
        )
        assert applied is Applied.APPLIED  # RUNNING was read in this same transaction
        await repo.insert_task(
            tx,
            task_id=new_task_id(),
            investigation_id=investigation_id,
            agent_id=AgentId.ANALYSIS,
            task_type=template.task_type,
            deadline=min(now + timedelta(seconds=settings.analysis_deadline_seconds), inv.deadline),
            token_reservation=cap - inv.tokens_used,
            now=now,
        )
    return AnalysisAdvance.STARTED
