from __future__ import annotations

import json
from pathlib import Path

import httpx

from nexus_analysis.main import create_app
from nexus_analysis.settings import ANALYSIS_MODEL, AnalysisSettings
from nexus_shared.security import TokenRegistry
from nexus_shared.testing import InMemorySpanExporter

from .conftest import (
    AGENT_MANIFESTS,
    FIXTURES,
    GRANT,
    ScriptedProvider,
    context,
    make_request,
    valid_output_for,
)

ORCH = {"Authorization": "Bearer " + "o" * 40}


def _settings(tmp_path: Path, **kw) -> AnalysisSettings:
    return AnalysisSettings(
        service_token="s" * 40,
        nexus_llm_mode="replay",
        sqlite_path=tmp_path / "analysis.sqlite",
        agent_manifests_dir=AGENT_MANIFESTS,
        fixtures_dir=FIXTURES,
        replay_dir=tmp_path / "replay",
        context_service_url="http://cs",
        context_backoff_seconds=0,
        **kw,
    )


def test_analysis_identity_and_model(monkeypatch) -> None:
    ok = AnalysisSettings(service_token="s" * 40, nexus_llm_mode="replay")
    assert ok.service_name == "analysis-agent" and ok.sqlite_path == Path("var/analysis.sqlite")
    assert ANALYSIS_MODEL == "gpt-5.4-2026-03-05"
    assert ok.openai_model_analysis == ANALYSIS_MODEL and ok.llm_model == ANALYSIS_MODEL
    monkeypatch.setenv("OPENAI_MODEL_ANALYSIS", "gpt-test-2026-01-01")
    monkeypatch.setenv("OPENAI_MODEL_EXTRACT", "gpt-extract-2026-01-01")
    env = AnalysisSettings(service_token="s" * 40, nexus_llm_mode="replay")
    assert env.llm_model == "gpt-test-2026-01-01"


async def _app(tmp_path: Path, handler):
    exporter = InMemorySpanExporter()
    provider = ScriptedProvider(valid_output_for)
    app = create_app(
        _settings(tmp_path),
        token_registry=TokenRegistry({"orchestrator": "o" * 40}),
        provider=provider,
        context_transport=httpx.MockTransport(handler),
        span_exporter=exporter,
    )
    return app, provider, exporter


async def test_api_rejects_without_grant(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500)

    app, provider, _ = await _app(tmp_path, handler)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://a") as c,
    ):
        body = make_request(task_grant=None).model_dump(mode="json")
        r = await c.post("/v1/tasks", json=body, headers=ORCH)
        assert r.status_code == 202 and r.json()["status"] == "REJECTED"
        await app.state.runner.drain()
        res = (await c.get("/v1/tasks/tsk_ana1", headers=ORCH)).json()
    assert res["status"] == "REJECTED"
    assert res["error"]["code"] == "task_rejected"
    assert calls == [] and provider.calls == []


async def test_api_reads_context_and_submits_assessment(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=context().model_dump(mode="json"))
        return httpx.Response(201, json={"assessment_id": "asm_1"})

    app, provider, exporter = await _app(tmp_path, handler)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://a") as c,
    ):
        card = (await c.get("/.well-known/agent-card.json")).json()
        assert card["id"] == "analysis-agent"
        assert card["task_types"] == ["assess_findings"] and card["clearance"] == "DEMO-MID"
        r = await c.post("/v1/tasks", json=make_request().model_dump(mode="json"), headers=ORCH)
        assert r.status_code == 202 and r.json()["status"] == "SUBMITTED"
        await app.state.runner.drain()
        res = (await c.get("/v1/tasks/tsk_ana1", headers=ORCH)).json()
    assert res["status"] == "COMPLETED", res
    assert res["assessment_id"] == "asm_1"
    assert [(q.method, q.url.path) for q in calls] == [
        ("GET", "/v1/investigations/inv_test1/context"),
        ("POST", "/v1/assessments"),
    ]
    assert calls[0].headers["X-Nexus-Task-Grant"] == GRANT
    sent = json.loads(calls[1].content)
    assert sent["task_id"] == "tsk_ana1" and sent["prompt_version"] == "analysis-assess@1.0.0"
    names = {s.name for s in exporter.get_finished_spans()}
    assert {"task.run", "analysis.assess", "gen_ai.generate"} <= names
