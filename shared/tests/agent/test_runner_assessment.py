"""S4b FR-301a/FR-302: the runtime hands ``spec.run`` a bound ``/context`` reader and submits an
``AssessmentSubmission`` outcome to ``POST /v1/assessments`` (Context Service stubbed at the HTTP
boundary)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from opentelemetry import trace

from nexus_contracts.a2a.task import AgentTaskStatus, TaskRequest, TaskUsage
from nexus_contracts.api.assessments import AssessmentSubmission
from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.common import AgentId
from nexus_contracts.scenario.manifest import AgentManifest
from nexus_shared.agent.app import create_agent_app
from nexus_shared.agent.context_client import (
    ContextRefused,
    ContextServiceClient,
    ContextUnavailable,
)
from nexus_shared.agent.spec import ContextReader, PipelineOutcome
from nexus_shared.llm import LLMProvider, TokenBudget
from nexus_shared.security import TASK_GRANT_HEADER, TASK_ID_HEADER

from .test_runtime_fake_spec import (
    ORCH,
    FakeSpec,
    NullProvider,
    client,
    completed_with_batch,
    cs_accepting,
    drain,
    orchestrator_only,
    req,
    settings_for,
)

GRANT = "cGF5bG9hZA.c2ln"
ASM_ID = "asm_01TEST"


def submission() -> AssessmentSubmission:
    return AssessmentSubmission.model_validate(
        {
            "task_id": "tsk_1",
            "investigation_id": "inv_test1",
            "attempt": 1,
            "schema_version": "1",
            "summary": "One conclusion.",
            "model_id": "fake-model",
            "prompt_version": "fake@1.0.0",
            "conclusions": [
                {
                    "statement": "c",
                    "kind": "INFERENCE",
                    "confidence": 0.5,
                    "confidence_band": "MODERATE",
                    "supporting_finding_ids": ["fnd_1"],
                }
            ],
        }
    )


def completed_with_assessment() -> PipelineOutcome:
    return PipelineOutcome(
        status=AgentTaskStatus.COMPLETED,
        batch=None,
        assessment=submission(),
        usage=TaskUsage(input_tokens=10, output_tokens=5, llm_calls=1),
        model_id="fake-model",
        prompt_version="fake@1.0.0",
        error=None,
        summary="Assessment ready.",
    )


@dataclass
class ReadingSpec(FakeSpec):
    """A FakeSpec that reads ``/context`` through the reader the runtime hands it."""

    contexts: list[InvestigationContext] = field(default_factory=list)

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
        assert context is not None
        self.contexts.append(await context.get_context())
        return await super().run(
            request,
            provider=provider,
            manifest=manifest,
            fixtures_root=fixtures_root,
            budget=budget,
            tracer=tracer,
            context=context,
        )


def cs_stub(
    on_assessment: Callable[[dict[str, Any]], httpx.Response],
    seen: list[httpx.Request] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.method == "GET" and request.url.path.endswith("/context"):
            return httpx.Response(
                200, json={"investigation_id": "inv_test1", "status": "ANALYZING", "findings": []}
            )
        if request.url.path == "/v1/assessments":
            return on_assessment(json.loads(request.content))
        return httpx.Response(404, json={"title": "x", "status": 404})

    return httpx.MockTransport(handler)


def _problem(status: int, **kw: object) -> httpx.Response:
    return httpx.Response(status, json={"title": "x", "status": status, **kw})


async def _run_task(
    tmp_path: Path, spec: FakeSpec, transport: httpx.MockTransport
) -> dict[str, Any]:
    app = create_agent_app(
        spec,
        settings_for(tmp_path, service_name="geoint-agent"),
        token_registry=orchestrator_only(),
        provider=NullProvider(),
        context_transport=transport,
    )
    async with client(app) as c:
        r = await c.post("/v1/tasks", json=req(task_grant=GRANT), headers=ORCH)
        assert r.status_code == 202
        await drain(app)
        return (await c.get("/v1/tasks/tsk_1", headers=ORCH)).json()


def _spec(outcome: PipelineOutcome) -> FakeSpec:
    return FakeSpec(
        agent_id=AgentId.GEOINT, task_types=("analyze_synthetic_geospatial",), outcome=outcome
    )


async def test_assessment_outcome_is_submitted_and_reported(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []
    body = await _run_task(
        tmp_path,
        _spec(completed_with_assessment()),
        cs_stub(lambda b: httpx.Response(201, json={"assessment_id": ASM_ID}), seen),
    )
    assert body["status"] == "COMPLETED", body
    assert body["assessment_id"] == ASM_ID and body["finding_ids"] == []
    posts = [r for r in seen if r.url.path == "/v1/assessments"]
    assert len(posts) == 1 and not any(r.url.path == "/v1/findings:batch" for r in seen)
    assert posts[0].headers[TASK_GRANT_HEADER] == GRANT
    assert json.loads(posts[0].content)["task_id"] == "tsk_1"


async def test_assessment_already_committed_reports_committed_id(tmp_path: Path) -> None:
    body = await _run_task(
        tmp_path,
        _spec(completed_with_assessment()),
        cs_stub(lambda b: _problem(409, code="already_committed", assessment_id="asm_EARLIER")),
    )
    assert body["status"] == "COMPLETED", body
    assert body["assessment_id"] == "asm_EARLIER"
    assert "already committed" in body["summary"]


async def test_assessment_cancelled_marks_canceled(tmp_path: Path) -> None:
    body = await _run_task(
        tmp_path,
        _spec(completed_with_assessment()),
        cs_stub(lambda b: _problem(409, code="investigation_cancelled")),
    )
    assert body["status"] == "CANCELED", body
    assert body["assessment_id"] is None


async def test_assessment_422_fails_unknown_finding_reference(tmp_path: Path) -> None:
    body = await _run_task(
        tmp_path,
        _spec(completed_with_assessment()),
        cs_stub(lambda b: _problem(422, code="unknown_finding_reference")),
    )
    assert body["status"] == "FAILED", body
    assert body["error"]["code"] == ErrorCode.UNKNOWN_FINDING_REFERENCE.value
    assert body["assessment_id"] is None


async def test_reader_sends_task_id_and_grant_headers(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []
    spec = ReadingSpec(
        agent_id=AgentId.GEOINT,
        task_types=("analyze_synthetic_geospatial",),
        outcome=completed_with_assessment(),
    )
    body = await _run_task(
        tmp_path,
        spec,
        cs_stub(lambda b: httpx.Response(201, json={"assessment_id": ASM_ID}), seen),
    )
    assert body["status"] == "COMPLETED", body
    gets = [r for r in seen if r.method == "GET"]
    assert len(gets) == 1
    assert gets[0].url.path == "/v1/investigations/inv_test1/context"
    assert gets[0].headers[TASK_ID_HEADER] == "tsk_1"
    assert gets[0].headers[TASK_GRANT_HEADER] == GRANT
    assert spec.contexts[0].investigation_id == "inv_test1"


async def test_batch_path_unchanged(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []
    accepting = cs_accepting()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return accepting.handle_request(request)

    body = await _run_task(tmp_path, _spec(completed_with_batch()), httpx.MockTransport(handler))
    assert body["status"] == "COMPLETED", body
    assert body["finding_ids"] == ["fnd_0"] and body["assessment_id"] is None
    assert [r.url.path for r in seen] == ["/v1/findings:batch"]
    assert TASK_GRANT_HEADER not in seen[0].headers


# --- client-level: get_context / submit_assessment mapping ---


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> ContextServiceClient:
    return ContextServiceClient(
        "http://cs", "s" * 40, backoff_s=0, transport=httpx.MockTransport(handler)
    )


async def test_get_context_retries_then_unavailable() -> None:
    calls: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("down", request=r)
        return _problem(503)

    try:
        await _client(handler).get_context("inv_test1", task_id="tsk_1", grant=GRANT)
    except ContextUnavailable:
        pass
    else:
        raise AssertionError("expected ContextUnavailable")
    assert len(calls) == 3


async def test_get_context_403_and_404_are_refused_without_retry() -> None:
    for status in (403, 404):
        calls: list[int] = []

        def handler(r: httpx.Request, s: int = status, c: list[int] = calls) -> httpx.Response:
            c.append(1)
            return _problem(s)

        try:
            await _client(handler).get_context("inv_test1", task_id="tsk_1", grant=None)
        except ContextRefused as exc:
            assert exc.status == status
        else:
            raise AssertionError("expected ContextRefused")
        assert len(calls) == 1


async def test_get_context_without_grant_omits_the_header() -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(
            200, json={"investigation_id": "inv_test1", "status": "ANALYZING", "findings": []}
        )

    ctx = await _client(handler).get_context("inv_test1", task_id="tsk_1", grant=None)
    assert ctx.findings == []
    assert TASK_GRANT_HEADER not in seen[0].headers and seen[0].headers[TASK_ID_HEADER] == "tsk_1"


async def test_submit_assessment_mapping() -> None:
    sub = submission()
    replay = _client(lambda r: httpx.Response(200, json={"assessment_id": ASM_ID}))
    res = await replay.submit_assessment(sub, grant=GRANT)
    assert res.assessment_id == ASM_ID and res.error is None and not res.already_committed
    res = await _client(lambda r: _problem(409, code="schema_invalid")).submit_assessment(
        sub, grant=GRANT
    )
    assert res.error is ErrorCode.SUBMISSION_REJECTED and res.assessment_id is None
    res = await _client(lambda r: _problem(422, code="schema_invalid")).submit_assessment(
        sub, grant=GRANT
    )
    assert res.error is ErrorCode.SUBMISSION_REJECTED
    res = await _client(lambda r: _problem(403, code="forbidden")).submit_assessment(
        sub, grant=GRANT
    )
    assert res.error is ErrorCode.SUBMISSION_REJECTED
    calls: list[int] = []

    def flaky(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _problem(502)

    res = await _client(flaky).submit_assessment(sub, grant=GRANT)
    assert res.error is ErrorCode.CONTEXT_UNAVAILABLE and len(calls) == 3
