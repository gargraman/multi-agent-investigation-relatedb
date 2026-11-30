"""Analysis task pipeline (S4b FR-303..FR-308). Pure: no HTTP of its own, no database.

Steps, in order: validate the request → read the investigation context once through the
runtime's ``ContextReader`` → zero findings ends ``FAILED(no_findings)`` with no LLM call → alias
the findings ``F1…Fn`` and build the prompt input → one structured LLM call (plus at most one
repair) → an alias outside ``F1…Fn`` ends ``FAILED(unknown_finding_reference)`` with nothing
submitted → drop malformed edges → map aliases back to finding ids → prepend the fixed gap lines →
a COMPLETED outcome carrying the ``AssessmentSubmission`` the runtime submits.

The ``analysis.assess`` span carries counts and the outcome status only (spec §12, NFR-202):
never a finding id, an alias map, the grant or any text.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path

from opentelemetry import trace
from pydantic import ValidationError

from nexus_analysis.aliases import alias_findings
from nexus_analysis.checks import check_aliases, clean_edges, gap_lines
from nexus_analysis.inputs import build_input
from nexus_analysis.prompts import load_prompt
from nexus_analysis.schemas import SCHEMA_VERSION, AliasEdge, AnalysisLlmOutput
from nexus_contracts.a2a.task import AgentTaskStatus, TaskError, TaskRequest, TaskUsage
from nexus_contracts.api.assessments import (
    AssessmentSubmission,
    Conclusion,
    Contradiction,
    EdgeType,
    ProposedEdge,
)
from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.common import AgentId
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_shared.agent.context_client import ContextRefused, ContextUnavailable
from nexus_shared.agent.llm_steps import classify_with_repair
from nexus_shared.agent.spec import ContextReader, PipelineOutcome
from nexus_shared.llm import LLMProvider, ReplayKeyContext, TokenBudget

log = logging.getLogger(__name__)
_TRACER = trace.get_tracer("nexus_analysis")

AGENT_ID = AgentId.ANALYSIS
TASK_TYPES: tuple[str, ...] = ("assess_findings",)
SUPPORTED_CONTRACT_MAJOR = "1"
LLM_TASK = "analysis-assess"
SPAN_NAME = "analysis.assess"

__all__ = [
    "AGENT_ID",
    "LLM_TASK",
    "TASK_TYPES",
    "PipelineOutcome",
    "run",
    "to_submission",
    "validate_request",
]


def validate_request(request: TaskRequest, manifest: AgentManifest | None) -> ErrorCode | None:
    """FR-303 step 1. ``TASK_REJECTED`` on a wrong task type, a missing grant, an unsupported
    contract major or an unknown scenario."""
    if request.task_type not in TASK_TYPES:
        return ErrorCode.TASK_REJECTED
    if not request.task_grant:
        return ErrorCode.TASK_REJECTED
    if request.contract_version.split(".", 1)[0] != SUPPORTED_CONTRACT_MAJOR:
        return ErrorCode.TASK_REJECTED
    if manifest is None or manifest.scenario_id != request.scenario_id:
        return ErrorCode.TASK_REJECTED
    return None


def to_submission(
    request: TaskRequest,
    out: AnalysisLlmOutput,
    edges: list[AliasEdge],
    alias_to_id: Mapping[str, str],
    *,
    model_id: str,
    prompt_version: str,
) -> AssessmentSubmission:
    """Map an alias-form output back to finding ids. ``out`` must have passed ``check_aliases``
    and ``edges`` ``clean_edges``. Gap lines for ``missing_sources`` come first (FR-307)."""
    ids = alias_to_id
    return AssessmentSubmission(
        task_id=request.task_id,
        investigation_id=request.investigation_id,
        attempt=request.attempt,
        schema_version=SCHEMA_VERSION,
        model_id=model_id,
        prompt_version=prompt_version,
        summary=out.summary.strip(),
        conclusions=[
            Conclusion(
                statement=c.statement.strip(),
                kind=c.kind,
                confidence=round(c.confidence, 4),
                confidence_band=c.confidence_band,
                supporting_finding_ids=[ids[a] for a in c.supporting_findings],
                limitations=[x.strip() for x in c.limitations],
            )
            for c in out.conclusions
        ],
        contradictions=[
            Contradiction(
                finding_ids=[ids[a] for a in c.findings],
                description=c.description.strip(),
                effect_on_confidence=c.effect_on_confidence.strip(),
            )
            for c in out.contradictions
        ],
        information_gaps=gap_lines(request.missing_sources)
        + [g.strip() for g in out.information_gaps],
        follow_up_questions=[q.strip() for q in out.follow_up_questions],
        proposed_edges=[
            ProposedEdge(
                type=EdgeType(e.type),
                source_finding_id=ids[e.source],
                target_finding_id=ids[e.target],
            )
            for e in edges
        ],
    )


async def run(
    request: TaskRequest,
    *,
    provider: LLMProvider,
    manifest: AgentManifest,
    fixtures_root: Path,
    budget: TokenBudget,
    tracer: trace.Tracer | None = None,
    context: ContextReader | None = None,
) -> PipelineOutcome:
    """Run one task attempt. Never raises for expected failures (context errors included);
    returns a FAILED outcome. ``fixtures_root`` is accepted for the shared ``AgentSpec`` contract
    and unused: analysis reads findings, not evidence."""
    tracer = tracer or _TRACER
    prompt = load_prompt()
    usage = TaskUsage(input_tokens=0, output_tokens=0, llm_calls=0)
    warnings: list[str] = []
    model_id: str | None = None
    counts = {"finding_count": 0, "proposed_edges": 0, "dropped_edges": 0}

    with tracer.start_as_current_span(SPAN_NAME) as span:

        def done(
            status: AgentTaskStatus,
            summary: str,
            *,
            code: ErrorCode | None = None,
            assessment: AssessmentSubmission | None = None,
        ) -> PipelineOutcome:
            for name, value in counts.items():
                span.set_attribute(f"nexus.analysis.{name}", value)
            span.set_attribute("nexus.assessment.status", status.value)
            return PipelineOutcome(
                status=status,
                batch=None,
                assessment=assessment,
                usage=usage,
                model_id=model_id,
                prompt_version=prompt.version,
                error=TaskError.for_code(code) if code else None,
                summary=summary,
                warnings=list(warnings),
                candidate_count=counts["finding_count"],
            )

        def failed(code: ErrorCode) -> PipelineOutcome:
            return done(AgentTaskStatus.FAILED, f"Task failed: {code.value}.", code=code)

        rejected = validate_request(request, manifest)
        if rejected is not None:
            return done(AgentTaskStatus.REJECTED, "Task rejected by agent policy.", code=rejected)

        # 1. Read the context once (the runtime's reader carries task id + grant).
        if context is None:  # the runtime always binds one; defensive
            return failed(ErrorCode.CONTEXT_UNAVAILABLE)
        try:
            ctx: InvestigationContext = await context.get_context()
        except ContextUnavailable:
            log.warning("context read unavailable")
            return failed(ErrorCode.CONTEXT_UNAVAILABLE)
        except ContextRefused as exc:
            if exc.status in (403, 404):
                log.warning("context read forbidden", extra={"status": exc.status})
                return failed(ErrorCode.FORBIDDEN)
            log.warning("context read refused", extra={"status": exc.status})
            warnings.append(f"context read refused with status {exc.status}")
            return failed(ErrorCode.CONTEXT_UNAVAILABLE)

        # 2. Zero findings: no LLM call.
        n = len(ctx.findings)
        counts["finding_count"] = n
        if n == 0:
            return failed(ErrorCode.NO_FINDINGS)

        # 3. Alias, build the input, one structured call (+1 repair).
        alias_to_id, _ = alias_findings(ctx.findings)
        input_data = build_input(
            ctx, alias_to_id, request.missing_sources, request.objective, manifest=manifest
        )
        key_context = ReplayKeyContext(
            scenario_id=request.scenario_id,
            agent_id=AGENT_ID.value,
            task_type=request.task_type,
            schema_version=SCHEMA_VERSION,
        )
        result = await classify_with_repair(
            provider=provider,
            prompt=prompt,
            input_data=input_data,
            output_schema=AnalysisLlmOutput,
            check=lambda out: [],
            budget=budget,
            key_context=key_context,
            llm_task=LLM_TASK,
            tracer=tracer,
        )
        usage = result.usage
        model_id = result.model_id
        if result.error is not None:
            return failed(result.error)
        assert isinstance(result.output, AnalysisLlmOutput) and result.model_id is not None
        out = result.output

        # 4. An invented alias fails the whole task; nothing is submitted.
        unknown = check_aliases(out, n)
        if unknown:
            log.error("model cited unknown finding aliases", extra={"count": len(unknown)})
            return failed(ErrorCode.UNKNOWN_FINDING_REFERENCE)

        # 5. Drop malformed / duplicate / excess edges; the rest goes ahead.
        edges, edge_warnings = clean_edges(out.proposed_edges, n)
        warnings.extend(edge_warnings)
        counts["proposed_edges"] = len(edges)
        counts["dropped_edges"] = len(out.proposed_edges) - len(edges)

        # 6-7. Map aliases to ids; gap lines first.
        try:
            assessment = to_submission(
                request,
                out,
                edges,
                alias_to_id,
                model_id=result.model_id,
                prompt_version=prompt.version,
            )
        except ValidationError as exc:  # defensive: built from validated, checked parts
            log.error("assessment invalid", extra={"errors": exc.error_count()})
            return failed(ErrorCode.SCHEMA_INVALID)

        # 8. COMPLETED; the runtime submits.
        return done(
            AgentTaskStatus.COMPLETED,
            f"Assessment of {n} finding(s): {len(assessment.conclusions)} conclusion(s), "
            f"{len(assessment.contradictions)} contradiction(s), {len(edges)} proposed edge(s).",
            assessment=assessment,
        )
