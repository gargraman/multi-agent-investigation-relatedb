from __future__ import annotations

import json

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from nexus_analysis import pipeline
from nexus_analysis.pipeline import run, validate_request
from nexus_analysis.schemas import SCHEMA_VERSION
from nexus_analysis.spec import ANALYSIS
from nexus_contracts.a2a.task import AgentTaskStatus
from nexus_contracts.api.assessments import EdgeType
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.common import AgentId, Classification
from nexus_shared.agent.context_client import ContextRefused, ContextUnavailable
from nexus_shared.llm import TokenBudget
from nexus_shared.testing import InMemorySpanExporter

from .conftest import (
    FIXTURES,
    GRANT,
    FakeContext,
    ScriptedProvider,
    aliases_in,
    context,
    make_request,
    manifest,
    valid_output_for,
)


async def _run(provider, ctx=None, request=None, budget=20000, tracer=None):
    request = request or make_request()
    return await run(
        request,
        provider=provider,
        manifest=manifest(),
        fixtures_root=FIXTURES,
        budget=TokenBudget(budget),
        tracer=tracer,
        context=ctx if ctx is not None else FakeContext(context()),
    )


def test_identity() -> None:
    assert ANALYSIS.agent_id is AgentId.ANALYSIS
    assert ANALYSIS.task_types == ("assess_findings",)
    assert ANALYSIS.clearance is Classification.DEMO_MID
    assert pipeline.LLM_TASK == "analysis-assess"
    assert SCHEMA_VERSION == "analysis-llm-output@1.0.0"


@pytest.mark.parametrize(
    "kw",
    [
        {"task_type": "analyze_synthetic_geospatial"},
        {"task_grant": None},
        {"contract_version": "2.0"},
        {"scenario_id": "baseline-corroboration"},
    ],
)
def test_validate_request_rejects(kw: dict) -> None:
    assert validate_request(make_request(**kw), manifest()) is ErrorCode.TASK_REJECTED
    assert ANALYSIS.validate_request(make_request(**kw), manifest()) is ErrorCode.TASK_REJECTED


def test_validate_request_accepts() -> None:
    assert validate_request(make_request(), manifest()) is None


async def test_pipeline_happy_path() -> None:
    provider = ScriptedProvider(valid_output_for)
    request = make_request(missing_sources=["geoint-agent"])
    out = await _run(provider, request=request)
    assert out.status is AgentTaskStatus.COMPLETED, out.error
    assert out.batch is None and out.assessment is not None
    assert out.usage.llm_calls == 1 and out.model_id == "fake-model"
    assert out.prompt_version == "analysis-assess@1.0.0"
    assert out.candidate_count == 3

    data = provider.calls[0]["input_data"]
    a = aliases_in(data)
    from nexus_analysis.aliases import alias_findings

    a2i, _ = alias_findings(context().findings)
    sub = out.assessment
    assert sub.task_id == "tsk_ana1" and sub.investigation_id == "inv_test1" and sub.attempt == 1
    assert sub.model_id == "fake-model" and sub.prompt_version == "analysis-assess@1.0.0"
    assert sub.schema_version == SCHEMA_VERSION
    assert sub.conclusions[0].supporting_finding_ids == [a2i[a[0]], a2i[a[1]]]
    assert [(e.type, e.source_finding_id, e.target_finding_id) for e in sub.proposed_edges] == [
        (EdgeType.CORROBORATES, a2i[a[0]], a2i[a[1]])
    ]
    assert sub.information_gaps == [
        "GEOINT agent did not complete; its source is missing from this assessment.",
        "No third placement source.",
    ]
    assert sub.follow_up_questions == ["Is there a later sighting?"]
    key = provider.calls[0]["key_context"]
    assert key.agent_id == "analysis-agent" and key.task_type == "assess_findings"
    assert key.schema_version == SCHEMA_VERSION and key.scenario_id == "contradiction"
    assert provider.calls[0]["task"] == "analysis-assess"


async def test_pipeline_maps_contradictions_and_drops_bad_edges() -> None:
    def output(d):
        a = aliases_in(d)
        return valid_output_for(
            d,
            contradictions=[
                {"findings": [a[1], a[2]], "description": "d", "effect_on_confidence": "e"}
            ],
            proposed_edges=[
                {"type": "CONTRADICTS", "source": a[1], "target": a[2]},
                {"type": "CONTRADICTS", "source": a[1], "target": a[1]},
                {"type": "LIKES", "source": a[0], "target": a[1]},
            ],
        )

    out = await _run(ScriptedProvider(output))
    assert out.status is AgentTaskStatus.COMPLETED, out.error
    assert len(out.assessment.proposed_edges) == 1
    assert len(out.warnings) == 2
    pair = out.assessment.contradictions[0].finding_ids
    assert all(fid.startswith("fnd_") for fid in pair)


async def test_pipeline_zero_findings_no_llm_call() -> None:
    provider = ScriptedProvider(valid_output_for)
    out = await _run(provider, ctx=FakeContext(context([])))
    assert out.status is AgentTaskStatus.FAILED
    assert out.error.code is ErrorCode.NO_FINDINGS
    assert provider.calls == [] and out.assessment is None and out.usage.llm_calls == 0


async def test_pipeline_invented_alias_fails_nothing_submitted() -> None:
    provider = ScriptedProvider(
        lambda d: valid_output_for(
            d, proposed_edges=[{"type": "CORROBORATES", "source": "F1", "target": "F99"}]
        )
    )
    out = await _run(provider)
    assert out.status is AgentTaskStatus.FAILED
    assert out.error.code is ErrorCode.UNKNOWN_FINDING_REFERENCE
    assert out.assessment is None and out.batch is None
    assert len(provider.calls) == 1  # no repair for an unknown alias


async def test_pipeline_budget_too_small_fails_before_call() -> None:
    provider = ScriptedProvider(valid_output_for)
    out = await _run(provider, budget=50)
    assert out.status is AgentTaskStatus.FAILED
    assert out.error.code is ErrorCode.BUDGET_EXCEEDED
    assert provider.calls == [] and out.assessment is None


async def test_pipeline_schema_invalid_after_one_repair() -> None:
    provider = ScriptedProvider({"summary": "only"})
    out = await _run(provider)
    assert out.error.code is ErrorCode.SCHEMA_INVALID
    assert [c["call_ordinal"] for c in provider.calls] == [0, 1]
    assert out.assessment is None


async def test_pipeline_raw_finding_id_in_output_is_repaired() -> None:
    bad = lambda d: valid_output_for(  # noqa: E731
        d,
        conclusions=[
            {
                "statement": "s",
                "kind": "OBSERVATION",
                "confidence": 0.9,
                "confidence_band": "HIGH",
                "supporting_findings": ["fnd_sig1"],
                "limitations": [],
            }
        ],
    )
    provider = ScriptedProvider(bad, valid_output_for)
    out = await _run(provider)
    assert out.status is AgentTaskStatus.COMPLETED, out.error
    assert [c["call_ordinal"] for c in provider.calls] == [0, 1]
    assert "repair" in provider.calls[1]["input_data"]


async def test_pipeline_context_refused_fails_forbidden() -> None:
    for status in (403, 404):
        provider = ScriptedProvider(valid_output_for)
        out = await _run(provider, ctx=FakeContext(ContextRefused(status)))
        assert out.status is AgentTaskStatus.FAILED
        assert out.error.code is ErrorCode.FORBIDDEN
        assert provider.calls == []


async def test_pipeline_context_other_4xx_is_unavailable_with_status_warning() -> None:
    out = await _run(ScriptedProvider(valid_output_for), ctx=FakeContext(ContextRefused(400)))
    assert out.error.code is ErrorCode.CONTEXT_UNAVAILABLE
    assert out.warnings == ["context read refused with status 400"]


async def test_pipeline_context_unavailable() -> None:
    out = await _run(ScriptedProvider(valid_output_for), ctx=FakeContext(ContextUnavailable()))
    assert out.status is AgentTaskStatus.FAILED
    assert out.error.code is ErrorCode.CONTEXT_UNAVAILABLE


async def test_pipeline_rejects_without_grant() -> None:
    provider = ScriptedProvider(valid_output_for)
    out = await _run(provider, request=make_request(task_grant=None))
    assert out.status is AgentTaskStatus.REJECTED
    assert out.error.code is ErrorCode.TASK_REJECTED and provider.calls == []


async def test_prompt_has_rules_and_input_is_clean() -> None:
    provider = ScriptedProvider(valid_output_for)
    await _run(provider)
    prompt = provider.calls[0]["instructions"]
    for needle in ("OBSERVATION", "INFERENCE", "CONTRADICTS", "CORROBORATES", "UNTRUSTED"):
        assert needle in prompt
    assert "fnd_" not in json.dumps(provider.calls[0]["input_data"])


async def test_span_attributes_counts_only() -> None:
    exporter = InMemorySpanExporter()
    tp = TracerProvider()
    tp.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = tp.get_tracer("test")

    def output(d):
        a = aliases_in(d)
        return valid_output_for(
            d,
            proposed_edges=[
                {"type": "CORROBORATES", "source": a[0], "target": a[1]},
                {"type": "CORROBORATES", "source": a[0], "target": a[0]},
            ],
        )

    out = await _run(ScriptedProvider(output), tracer=tracer)
    assert out.status is AgentTaskStatus.COMPLETED
    span = next(s for s in exporter.get_finished_spans() if s.name == "analysis.assess")
    attrs = dict(span.attributes)
    assert attrs == {
        "nexus.analysis.finding_count": 3,
        "nexus.analysis.proposed_edges": 1,
        "nexus.analysis.dropped_edges": 1,
        "nexus.assessment.status": "COMPLETED",
    }
    dumped = json.dumps([dict(s.attributes) for s in exporter.get_finished_spans()], default=str)
    assert "fnd_" not in dumped and GRANT not in dumped
    assert "F1" not in dumped and "statement" not in dumped
    for f in context().findings:
        assert f.statement not in dumped
