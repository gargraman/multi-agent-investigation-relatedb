"""The agent plug-in contract (S3a): everything agent-specific the shared runtime needs.

The runtime (:mod:`nexus_shared.agent.app`, ``.api``, ``.runner``) owns HTTP, auth, the task store,
deadlines, the Context Service submit and telemetry. An :class:`AgentSpec` owns the rest: its
identity and task types, its submit-time policy check and its pure pipeline, which turns one
accepted ``TaskRequest`` into one :class:`PipelineOutcome`.

S4b FR-301a/FR-302: ``run`` also gets a read-only :class:`ContextReader` bound to the task (the
runtime keeps owning HTTP), and an outcome carries a findings batch **or** an assessment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from opentelemetry import trace

from nexus_contracts.a2a.task import AgentTaskStatus, TaskError, TaskRequest, TaskUsage
from nexus_contracts.api.assessments import AssessmentSubmission
from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.api.findings import FindingBatchRequest
from nexus_contracts.common import AgentId, Classification
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_shared.llm import LLMProvider, TokenBudget


class ContextReader(Protocol):
    """Read-only ``GET /v1/investigations/{id}/context`` for one task (S4b FR-301a).

    Bound by the runtime to the request's investigation, task id and grant; the spec never sees
    the headers. Raises ``ContextUnavailable`` (connect error / 5xx after retries) or
    ``ContextRefused`` (403/404 and other 4xx) from :mod:`nexus_shared.agent.context_client`."""

    async def get_context(self) -> InvestigationContext: ...


@dataclass(frozen=True)
class PipelineOutcome:
    """Result of one pipeline run.

    ``status`` is COMPLETED, FAILED or REJECTED (REJECTED only for requests that fail
    :func:`validate_request`; the API normally rejects those at submit). ``batch`` is ``None``
    when there are zero candidates or the run did not complete. ``assessment`` (S4b) is the
    analysis result to submit instead; a COMPLETED outcome carries ``batch`` or ``assessment``,
    never both. ``error`` is a ``TaskError`` (``.code`` / ``.category``) on FAILED/REJECTED."""

    status: AgentTaskStatus
    batch: FindingBatchRequest | None
    usage: TaskUsage
    model_id: str | None
    prompt_version: str
    error: TaskError | None
    summary: str
    warnings: list[str] = field(default_factory=list)
    candidate_count: int = 0
    assessment: AssessmentSubmission | None = None

    def __post_init__(self) -> None:
        if self.batch is not None and self.assessment is not None:
            raise ValueError("an outcome carries a findings batch or an assessment, not both")


@runtime_checkable
class AgentSpec(Protocol):
    agent_id: AgentId
    task_types: tuple[str, ...]
    role: str  # agent card text
    version: str  # agent package version (agent card, OpenAPI)
    clearance: Classification  # agent card; must match the policy.yaml write clearance

    def validate_request(
        self, request: TaskRequest, manifest: AgentManifest | None
    ) -> ErrorCode | None:
        """Submit-time policy check: ``TASK_REJECTED`` (or another code) to refuse the task."""
        ...

    async def run(
        self,
        request: TaskRequest,
        *,
        provider: LLMProvider,
        manifest: AgentManifest,
        fixtures_root: Path,
        budget: TokenBudget,
        tracer: trace.Tracer | None = None,
        context: ContextReader | None = None,
    ) -> PipelineOutcome:
        """Run one task attempt. Never raises for expected failures; returns a FAILED outcome.
        The runtime always passes ``context`` bound to ``request``; specialists ignore it."""
        ...
