"""S4a spec §12: span attributes ``nexus.audit.outcome``, ``nexus.filtered_above_clearance`` and
``nexus.assessment.rejected_edges``. Counts and outcome only: no ids, no statements (NFR-202)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from nexus_context_service.main import create_app
from nexus_shared.security import TokenRegistry
from nexus_shared.testing import InMemorySpanExporter

from . import test_assessments as base
from .conftest import (
    GEOINT,
    GEOINT_TOKEN,
    ORCH_TOKEN,
    SIGINT_TOKEN,
    batch_body,
    client_for,
    make_settings,
)
from .test_assessment_edges import edge, submit
from .test_findings_batch import _geoint_finding

seeded = base.seeded


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture
async def app(tmp_path: Path, exporter: InMemorySpanExporter) -> FastAPI:
    registry = TokenRegistry(
        {
            "orchestrator": ORCH_TOKEN,
            "sigint-agent": SIGINT_TOKEN,
            "geoint-agent": GEOINT_TOKEN,
            "analysis-agent": base.ANALYSIS_TOKEN,
        }
    )
    return create_app(make_settings(tmp_path), token_registry=registry, span_exporter=exporter)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with app.router.lifespan_context(app), client_for(app) as c:
        yield c


def _attrs(exporter: InMemorySpanExporter, key: str) -> list[Any]:
    return [s.attributes[key] for s in exporter.get_finished_spans() if key in s.attributes]


def _assert_on_request_span_only(
    exporter: InMemorySpanExporter, key: str, route: str, expected: Any
) -> None:
    """``key`` is on the HTTP server span for the route, and on no ``relate.tx`` span."""
    spans = exporter.get_finished_spans()
    server = [s for s in spans if s.name == route]
    assert len(server) == 1, [s.name for s in spans]
    assert server[0].attributes[key] == expected
    tx = [s for s in spans if s.name == "relate.tx"]
    assert tx, [s.name for s in spans]
    assert all(key not in s.attributes for s in tx)
    assert _attrs(exporter, key) == [expected]


async def test_filtered_analysis_read_sets_outcome_and_count(
    client: httpx.AsyncClient, exporter: InMemorySpanExporter, seeded: base.Seeded
) -> None:
    exporter.clear()
    await base.retrieve(client)  # seeded.high is DEMO-HIGH: hidden from analysis, counted
    route = "GET /v1/investigations/{id}/context"
    _assert_on_request_span_only(exporter, "nexus.audit.outcome", route, "FILTERED")
    _assert_on_request_span_only(exporter, "nexus.filtered_above_clearance", route, 1)
    for s in exporter.get_finished_spans():
        assert seeded.high not in str(dict(s.attributes))


async def test_search_sets_outcome_and_count_on_request_span(
    client: httpx.AsyncClient, exporter: InMemorySpanExporter, seeded: base.Seeded
) -> None:
    exporter.clear()
    r = await client.post(
        "/v1/search", json={"investigation_id": base.INV}, headers=base.analysis(base.TASK)
    )
    assert r.status_code == 200, r.text
    _assert_on_request_span_only(exporter, "nexus.audit.outcome", "POST /v1/search", "FILTERED")
    _assert_on_request_span_only(exporter, "nexus.filtered_above_clearance", "POST /v1/search", 1)


async def test_unfiltered_read_sets_success_and_zero(
    client: httpx.AsyncClient, exporter: InMemorySpanExporter, seeded: base.Seeded
) -> None:
    exporter.clear()
    r = await client.get(
        f"/v1/investigations/{base.INV_B}/context", headers=base.analysis(inv=base.INV_B)
    )
    assert r.status_code == 200, r.text
    route = "GET /v1/investigations/{id}/context"
    _assert_on_request_span_only(exporter, "nexus.audit.outcome", route, "SUCCESS")
    _assert_on_request_span_only(exporter, "nexus.filtered_above_clearance", route, 0)


async def test_assessment_sets_rejected_edge_count(
    client: httpx.AsyncClient, exporter: InMemorySpanExporter, seeded: base.Seeded
) -> None:
    await base.retrieve(client)
    geo = batch_body(base.INV, task_id="tsk_geo3", findings=[_geoint_finding("ENT-BRAVO")])
    [f3] = (await base._post_ok(client, "/v1/findings:batch", geo, GEOINT))["finding_ids"]
    good = edge("CORROBORATES", seeded.f1, seeded.f2)
    bad = edge("CORROBORATES", seeded.f1, f3)  # visible but never retrieved
    exporter.clear()
    await submit(client, [seeded.f1], [good, bad], base.TASK, do_retrieve=False)
    _assert_on_request_span_only(
        exporter, "nexus.assessment.rejected_edges", "POST /v1/assessments", 1
    )
    for s in exporter.get_finished_spans():
        assert f3 not in str(dict(s.attributes))
