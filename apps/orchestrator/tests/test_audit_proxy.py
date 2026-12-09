"""S5 FR-530..532: ``GET /api/v1/investigations/{id}/audit`` proxies the Context Service audit
summary (counts only). Same fake-Context-Service style as the S4a graph proxies."""

from __future__ import annotations

import pytest
from orch_testkit import SCENARIO, TOKEN, FakeAgent, FakeContextService, running

from nexus_contracts.api.audit import AuditSummary


@pytest.fixture
def fake() -> FakeContextService:
    return FakeContextService()


@pytest.fixture
def app(make_app, fake):
    agent = FakeAgent()
    agent.hold = True
    return make_app(fake, agent)


async def _create(client) -> str:
    resp = await client.post("/api/v1/investigations", json={"scenario_id": SCENARIO})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_audit_proxy_passes_through(app, fake) -> None:
    async with running(app) as client:
        inv = await _create(client)
        fake.audit_body = {**fake.audit_body, "investigation_id": inv}
        resp = await client.get(f"/api/v1/investigations/{inv}/audit")
    assert resp.status_code == 200, resp.text
    assert resp.json() == fake.audit_body
    assert AuditSummary.model_validate(resp.json()).reads[0].outcome == "FILTERED"
    sent = fake.requests[-1]
    assert sent.url.path == f"/v1/investigations/{inv}/audit-summary"
    assert sent.headers["authorization"] == f"Bearer {TOKEN}"


async def test_audit_proxy_unknown_investigation_404(app, fake) -> None:
    async with running(app) as client:
        before = len(fake.requests)
        resp = await client.get("/api/v1/investigations/inv_NOPE/audit")
    assert resp.status_code == 404
    assert [r for r in fake.requests[before:] if r.url.path != "/readyz"] == []


async def test_audit_proxy_context_404_is_404(app, fake) -> None:
    async with running(app) as client:
        inv = await _create(client)
        fake.proxy_status = 404
        resp = await client.get(f"/api/v1/investigations/{inv}/audit")
    assert resp.status_code == 404


async def test_audit_proxy_context_down_is_502(app, fake) -> None:
    async with running(app) as client:
        inv = await _create(client)
        fake.up = False
        resp = await client.get(f"/api/v1/investigations/{inv}/audit")
    assert resp.status_code == 502
    assert resp.json()["code"] == "context_unavailable"


async def test_audit_proxy_malformed_body_is_502(app, fake) -> None:
    async with running(app) as client:
        inv = await _create(client)
        fake.audit_body = {"investigation_id": inv, "reads": "nope"}
        resp = await client.get(f"/api/v1/investigations/{inv}/audit")
    assert resp.status_code == 502
