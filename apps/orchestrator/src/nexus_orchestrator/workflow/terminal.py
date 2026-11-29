"""Investigation terminal policy (FR-124; S2 FR-007 as revised by G1; S4b FR-311; §8.2, §8.4).

Evaluated only once **every task row is terminal** and no failed task still has a retry window
open (``TaskOutcome.retry_open``). ``tasks`` must be in manifest template order. A RUNNING
investigation can only end PARTIAL or FAILED (§8.2 has no RUNNING→COMPLETED edge).

=========================================================  ==================================
Situation (all task rows terminal, none retry-open)        Investigation
=========================================================  ==================================
no task rows at all (no template agent enabled)            FAILED  (agent_not_enabled)
no specialist COMPLETED                                    FAILED  (reason of first non-COMPLETED)
**analysis row**, analysis and every specialist COMPLETED  COMPLETED
**analysis row** COMPLETED, a specialist missing           PARTIAL (first missing specialist)
**analysis row** not COMPLETED (no re-dispatch left)       PARTIAL (the analysis task's reason)
no analysis row, ``analysis_enabled``                      undecided: ``advance_to_analysis``
                                                           creates the row or ends it
                                                           PARTIAL(budget_exceeded) (FR-310)
every specialist task COMPLETED (≥1), analysis disabled    PARTIAL (agent_not_enabled)
some specialist COMPLETED, some not, analysis disabled     PARTIAL (reason of first non-COMPLETED)
=========================================================  ==================================

Notes:

- "Reason of the first non-COMPLETED task" is that task's ``status_reason``, in template order.
  Without one: TIMED_OUT gives ``deadline_exceeded``, anything else ``analysis_policy_unmet``. There
  is no ``cancelled`` ErrorCode, and a user-cancelled investigation never reaches ``decide``.
- The analysis-disabled rows are the S2/S3 path (the analysis agent not in
  ``NEXUS_ENABLED_AGENTS``, or no analysis task in the template): ``agent_not_enabled`` appears
  only there. An analysis row exists only after ≥1 specialist COMPLETED (FR-310); a row without
  one falls through to the specialist rules.
- "Missing" specialists (FR-310, FR-311) are the **template** specialists minus the COMPLETED
  rows, in template order (``missing_specialists``): a template specialist that was never enabled
  has no row and counts as missing with ``agent_not_enabled``. ``dispatch`` builds the analysis
  request's ``missing_sources`` from the same helper, so the gap list and the terminal reason
  cannot drift.
- FR-007 says "SIGINT COMPLETED". This generalises it to "a specialist COMPLETED" (§8.4: analysis
  runs if at least one specialist completed).
- Row 1: FR-007's "otherwise FAILED(analysis_policy_unmet)" would hide the real cause, so the
  G1 code is used. ``skipped_agents`` on the RUNNING event lists every template agent.
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from dataclasses import dataclass

from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.api.states import InvestigationStatus, OrchestratorTaskState
from nexus_contracts.common import AgentId

SPECIALISTS = frozenset({AgentId.SIGINT, AgentId.GEOINT})


@dataclass(frozen=True)
class TaskOutcome:
    agent_id: AgentId
    state: OrchestratorTaskState
    reason: str | None = None  # the task row's ``status_reason``
    retry_open: bool = False  # a failed task whose retry window is still open: not final yet


@dataclass(frozen=True)
class TerminalDecision:
    status: InvestigationStatus
    reason: ErrorCode | None  # None only for COMPLETED


def _reason(task: TaskOutcome) -> ErrorCode:
    """The failing task's own code; a missing or unknown one falls back per FR-124."""
    if task.reason is not None:
        with contextlib.suppress(ValueError):
            return ErrorCode(task.reason)
    if task.state is OrchestratorTaskState.TIMED_OUT:
        return ErrorCode.DEADLINE_EXCEEDED
    return ErrorCode.ANALYSIS_POLICY_UNMET


def missing_specialists(
    template: Sequence[AgentId], tasks: Sequence[TaskOutcome]
) -> list[tuple[AgentId, ErrorCode]]:
    """The template's specialists that did not COMPLETE, in template order, each with its reason:
    the row's own (``_reason``), or ``agent_not_enabled`` when it has no row. Non-specialists in
    ``template`` (the analysis agent) are ignored. A pure function of stored rows + manifest."""
    rows = {t.agent_id: t for t in tasks}
    missing: list[tuple[AgentId, ErrorCode]] = []
    for agent in template:
        if agent not in SPECIALISTS:
            continue
        row = rows.get(agent)
        if row is None:
            missing.append((agent, ErrorCode.AGENT_NOT_ENABLED))
        elif row.state is not OrchestratorTaskState.COMPLETED:
            missing.append((agent, _reason(row)))
    return missing


def decide(
    tasks: Sequence[TaskOutcome],
    skipped: Sequence[AgentId],
    *,
    analysis_enabled: bool = False,
    template: Sequence[AgentId] | None = None,
) -> TerminalDecision | None:
    """``None`` while any task is non-terminal or still has a retry window open, and (with
    ``analysis_enabled``) while the analysis task is still to be created.

    ``tasks`` must be in manifest template order. ``skipped`` (template agents with no row) only
    matters once an analysis row exists: a skipped specialist is then missing (FR-311).
    ``template`` is the manifest's agent order; without it, the rows' order then ``skipped``.
    """
    if any(not t.state.is_terminal or t.retry_open for t in tasks):
        return None
    if not tasks:
        return TerminalDecision(InvestigationStatus.FAILED, ErrorCode.AGENT_NOT_ENABLED)
    specialists = [t for t in tasks if t.agent_id in SPECIALISTS]
    done = [t for t in specialists if t.state is OrchestratorTaskState.COMPLETED]
    analysis = next((t for t in tasks if t.agent_id is AgentId.ANALYSIS), None)
    if done and analysis is not None:  # FR-311
        if analysis.state is not OrchestratorTaskState.COMPLETED:
            return TerminalDecision(InvestigationStatus.PARTIAL, _reason(analysis))
        order = template if template is not None else [t.agent_id for t in tasks] + [*skipped]
        missing = missing_specialists(order, tasks)
        if not missing:
            return TerminalDecision(InvestigationStatus.COMPLETED, None)
        return TerminalDecision(InvestigationStatus.PARTIAL, missing[0][1])
    if done and analysis_enabled:
        return None  # FR-310: the analysis phase is next (or PARTIAL(budget_exceeded))
    if specialists and len(done) == len(specialists):
        return TerminalDecision(InvestigationStatus.PARTIAL, ErrorCode.AGENT_NOT_ENABLED)
    failing = next((t for t in tasks if t.state is not OrchestratorTaskState.COMPLETED), None)
    reason = _reason(failing) if failing else ErrorCode.ANALYSIS_POLICY_UNMET
    return TerminalDecision(
        InvestigationStatus.PARTIAL if done else InvestigationStatus.FAILED, reason
    )
