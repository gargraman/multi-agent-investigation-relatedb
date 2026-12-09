"""``GET /v1/investigations/{id}/audit-summary`` (S5 FR-530..532, S4a NFR-202).

Real embedded Relate store per test. The summary is counts only: it proves an above-clearance
read was filtered without ever naming a finding."""

import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from nexus_context_service.main import create_app
from nexus_contracts.api.audit import AuditSummary
from nexus_shared.security import TokenRegistry
from nexus_shared.testing import InMemorySpanExporter

from .conftest import (
    GEOINT_TOKEN,
    ORCH,
    ORCH_TOKEN,
    SIGINT,
    SIGINT_TOKEN,
    batch_body,
    client_for,
    create_body,
    finding,
    grant_header,
    make_settings,
)

INV = "inv_audsum"
ANALYSIS_TOKEN = "a" * 40
TASK = "tsk_audsum"
ANALYSIS = {
    "Authorization": f"Bearer {ANALYSIS_TOKEN}",
    "X-Nexus-Task-Id": TASK,
    **grant_header(TASK, INV),
}
URL = f"/v1/investigations/{INV}/audit-summary"


@pytest.fixture
async def app(tmp_path: Path) -> FastAPI:
    registry = TokenRegistry(
        {
            "orchestrator": ORCH_TOKEN,
            "sigint-agent": SIGINT_TOKEN,
            "geoint-agent": GEOINT_TOKEN,
            "analysis-agent": ANALYSIS_TOKEN,
        }
    )
    return create_app(
        make_settings(tmp_path), token_registry=registry, span_exporter=InMemorySpanExporter()
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with app.router.lifespan_context(app), client_for(app) as c:
        yield c


@pytest.fixture
async def high_ids(client: httpx.AsyncClient) -> list[str]:
    """An investigation holding one DEMO-HIGH finding (above the analysis clearance)."""
    r = await client.post("/v1/investigations", json=create_body(INV), headers=ORCH)
    assert r.status_code == 201, r.text
    body = batch_body(INV, task_id="tsk_sig", findings=[finding(classification="DEMO-HIGH")])
    r = await client.post("/v1/findings:batch", json=body, headers=SIGINT)
    assert r.status_code == 201, r.text
    return r.json()["finding_ids"]


async def test_audit_summary_counts_filtered_read(
    client: httpx.AsyncClient, high_ids: list[str]
) -> None:
    r = await client.get(f"/v1/investigations/{INV}/context", headers=ANALYSIS)
    assert r.status_code == 200, r.text
    r = await client.get(URL, headers=ORCH)
    assert r.status_code == 200, r.text
    summary = AuditSummary.model_validate(r.json())
    assert summary.investigation_id == INV
    [group] = [g for g in summary.reads if g.caller == "analysis-agent"]
    assert group.operation == "investigations.context"
    assert group.outcome == "FILTERED"
    assert group.count == 1
    assert group.filtered_above_clearance_total >= 1
    assert summary.denied_total == 0


async def test_audit_summary_sums_across_reads_and_counts_denials(
    client: httpx.AsyncClient, high_ids: list[str]
) -> None:
    for _ in range(2):
        r = await client.get(f"/v1/investigations/{INV}/context", headers=ANALYSIS)
        assert r.status_code == 200
    # a denied call against this investigation lands in a DENIED group and in denied_total
    assert (await client.get(URL, headers=SIGINT)).status_code == 403
    summary = AuditSummary.model_validate((await client.get(URL, headers=ORCH)).json())
    [filtered] = [g for g in summary.reads if g.outcome == "FILTERED"]
    assert filtered.count == 2
    assert filtered.filtered_above_clearance_total == 2
    [denied] = [g for g in summary.reads if g.outcome == "DENIED"]
    assert (denied.caller, denied.operation, denied.count) == ("sigint-agent", "audit.read", 1)
    assert denied.filtered_above_clearance_total == 0
    assert summary.denied_total == 1


async def test_audit_summary_has_no_ids(client: httpx.AsyncClient, high_ids: list[str]) -> None:
    await client.get(f"/v1/investigations/{INV}/context", headers=ANALYSIS)
    r = await client.get(URL, headers=ORCH)
    assert r.status_code == 200, r.text
    text = json.dumps(r.json())
    assert high_ids
    for fid in high_ids:
        assert fid not in text
    assert TASK not in text


async def test_audit_summary_unknown_investigation_404(client: httpx.AsyncClient) -> None:
    r = await client.get("/v1/investigations/inv_nope/audit-summary", headers=ORCH)
    assert r.status_code == 404


async def test_audit_summary_requires_audit_read(
    client: httpx.AsyncClient, high_ids: list[str]
) -> None:
    assert (await client.get(URL, headers=SIGINT)).status_code == 403
    assert (await client.get(URL, headers=ANALYSIS)).status_code == 403


async def test_audit_summary_is_not_itself_audited(
    client: httpx.AsyncClient, high_ids: list[str]
) -> None:
    first = AuditSummary.model_validate((await client.get(URL, headers=ORCH)).json())
    second = AuditSummary.model_validate((await client.get(URL, headers=ORCH)).json())
    assert first == second
    assert not [g for g in second.reads if g.operation == "audit.read"]
