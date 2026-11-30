"""Analysis as an :class:`~nexus_shared.agent.spec.AgentSpec` plug-in for the shared agent runtime.

Identity, task types and agent-card text live here; the submit-time policy check and the pure
pipeline are :func:`nexus_analysis.pipeline.validate_request` and
:func:`nexus_analysis.pipeline.run`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from opentelemetry import trace

from nexus_analysis import __version__, pipeline
from nexus_contracts.a2a.task import TaskRequest
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.common import AgentId, Classification
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_shared.agent.spec import AgentSpec, ContextReader, PipelineOutcome
from nexus_shared.llm import LLMProvider, TokenBudget


@dataclass(frozen=True)
class AnalysisSpec:
    agent_id: AgentId = pipeline.AGENT_ID
    task_types: tuple[str, ...] = pipeline.TASK_TYPES
    role: str = "Analysis: one assessment over the investigation's committed findings"
    version: str = __version__
    # = policy.yaml *read* clearance. Analysis has no write clearance (it submits assessments,
    # never findings), so the agent card shows what it may read (S4b FR-301, H2).
    clearance: Classification = Classification.DEMO_MID

    def validate_request(
        self, request: TaskRequest, manifest: AgentManifest | None
    ) -> ErrorCode | None:
        return pipeline.validate_request(request, manifest)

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
        return await pipeline.run(
            request,
            provider=provider,
            manifest=manifest,
            fixtures_root=fixtures_root,
            budget=budget,
            tracer=tracer,
            context=context,
        )


ANALYSIS: AgentSpec = AnalysisSpec()
