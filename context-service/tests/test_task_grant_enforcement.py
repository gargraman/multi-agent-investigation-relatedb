"""Signed task grant enforcement on the analysis caller's reads and submit (S4b FR-351, FR-352).

Reuses the S4a assessment fixtures (analysis token injected, seeded ``INV`` and ``INV_B``)."""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from nexus_context_service.settings import ContextServiceSettings
from nexus_contracts.api.problem import ProblemDetails
from nexus_shared.security import TASK_GRANT_HEADER, TASK_ID_HEADER

from . import test_assessments as base
from .conftest import ORCH, TASK_GRANT_SECRET, read, task_grant
from .test_assessments import INV, INV_B, TASK, URL, Seeded, assessment_body, retrieve

app = base.app
client = base.client
seeded = base.seeded

BEARER = {"Authorization": f"Bearer {base.ANALYSIS_TOKEN}"}
CONTEXT = f"/v1/investigations/{INV}/context"


def _read_headers(task: str = TASK, grant: str | None = None) -> dict[str, str]:
    headers = {**BEARER, TASK_ID_HEADER: task}
    if grant is not None:
        headers[TASK_GRANT_HEADER] = grant
    return headers


def _tampered(token: str) -> str:
    payload, sig = token.split(".")
    flipped = "A" if sig[0] != "A" else "B"
    return f"{payload}.{flipped}{sig[1:]}"


async def _denials(app: FastAPI) -> list[dict[str, Any]]:
    return await read(
        app,
        "MATCH (a:AuditEvent {authz:'DENIED'}) "
        "RETURN a.caller AS caller, a.actor AS actor, a.operation AS operation, "
        "a.target_id AS target, a.outcome AS outcome, a.task_id AS task_id ORDER BY a.at",
    )


async def _receipts(app: FastAPI) -> int:
    [row] = await read(app, "MATCH (:AuditEvent)-[r:RETURNED]->() RETURN count(r) AS c")
    return row["c"]


def _assert_forbidden(r: httpx.Response) -> None:
    assert r.status_code == 403, r.text
    assert ProblemDetails.model_validate(r.json()).code == "forbidden"


def _assert_denied_once(rows: list[dict[str, Any]], operation: str, target: str = INV) -> None:
    assert rows == [
        {
            "caller": "analysis-agent",
            "actor": "analysis-agent",
            "operation": operation,
            "target": target,
            "outcome": "DENIED",
            "task_id": None,  # no ids beyond the investigation
        }
    ]


# --- reads ---------------------------------------------------------------------------------------


async def test_context_without_grant_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    r = await client.get(CONTEXT, headers=_read_headers())
    _assert_forbidden(r)
    _assert_denied_once(await _denials(app), "investigations.context")
    assert await _receipts(app) == 0
    for fid in (seeded.f1, seeded.f2, seeded.low):
        assert fid not in r.text


async def test_context_tampered_grant_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    for bad in (_tampered(task_grant(TASK, INV)), "not-a-grant", "a.b.c"):
        _assert_forbidden(await client.get(CONTEXT, headers=_read_headers(grant=bad)))
    assert len(await _denials(app)) == 3
    assert await _receipts(app) == 0


async def test_context_grant_signed_with_other_secret_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    grant = task_grant(TASK, INV, secret="some-other-secret-that-is-long-enough")
    _assert_forbidden(await client.get(CONTEXT, headers=_read_headers(grant=grant)))


async def test_context_expired_grant_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    grant = task_grant(TASK, INV, exp=datetime.now(UTC) - timedelta(seconds=1))
    _assert_forbidden(await client.get(CONTEXT, headers=_read_headers(grant=grant)))
    _assert_denied_once(await _denials(app), "investigations.context")


async def test_context_grant_for_other_investigation_404_and_denied_audit(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    grant = task_grant(TASK, INV_B)
    r = await client.get(CONTEXT, headers=_read_headers(grant=grant))
    assert r.status_code == 404, r.text
    _assert_denied_once(await _denials(app), "investigations.context")
    assert await _receipts(app) == 0
    # Same body as an investigation that does not exist (S4a: 404, never 403, outside scope).
    unknown = await client.get(
        "/v1/investigations/inv_nope/context",
        headers=_read_headers(grant=task_grant(TASK, "inv_nope")),
    )
    assert unknown.status_code == 404
    keep = ("status", "code", "detail", "title")
    assert {k: r.json().get(k) for k in keep} == {k: unknown.json().get(k) for k in keep}


async def test_grant_for_task_a_with_task_b_header_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    grant = task_grant("tsk_task_a", INV)
    r = await client.get(CONTEXT, headers=_read_headers(task="tsk_task_b", grant=grant))
    _assert_forbidden(r)
    _assert_denied_once(await _denials(app), "investigations.context")
    assert await _receipts(app) == 0


async def test_search_requires_grant(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    body = {"investigation_id": INV}
    _assert_forbidden(await client.post("/v1/search", json=body, headers=_read_headers()))
    other = _read_headers(grant=task_grant(TASK, INV_B))
    r = await client.post("/v1/search", json=body, headers=other)
    assert r.status_code == 404, r.text  # the body investigation is the one checked
    rows = await _denials(app)
    assert [row["operation"] for row in rows] == ["search", "search"]
    assert {row["target"] for row in rows} == {INV}
    assert await _receipts(app) == 0
    ok = _read_headers(grant=task_grant(TASK, INV))
    r = await client.post("/v1/search", json=body, headers=ok)
    assert r.status_code == 200, r.text
    assert {seeded.f1, seeded.f2} <= {f["id"] for f in r.json()["findings"]}


async def _audits(app: FastAPI) -> int:
    [row] = await read(app, "OPTIONAL MATCH (a:AuditEvent) RETURN count(a) AS c")
    return row["c"]


def _assert_schema_invalid(r: httpx.Response, loc: list[str] | None = None) -> None:
    """The 422 FastAPI's own body/path validation returns (``install_error_handlers``)."""
    assert r.status_code == 422, r.text
    problem = ProblemDetails.model_validate(r.json())
    assert problem.code == "schema_invalid"
    assert problem.detail == "request body failed schema validation"
    if loc is not None:
        assert [e.loc for e in problem.errors or []] == [loc]


@pytest.mark.parametrize(
    ("content", "loc"),
    [
        ('{"investigation_id": "inv_bad id!"}', ["body", "investigation_id"]),
        ('{"investigation_id": "tsk_not_an_inv"}', ["body", "investigation_id"]),
        ('{"investigation_id": 42}', ["body", "investigation_id"]),
        ('{"investigation_id": null}', ["body", "investigation_id"]),
        ("{}", ["body", "investigation_id"]),
        ("[]", None),
        ("not json", None),
    ],
)
async def test_search_invalid_investigation_id_422_without_audit(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded, content: str, loc: list[str] | None
) -> None:
    """The denial audit target is never an unvalidated value: a malformed body investigation is
    the route's usual 422 and writes no audit row at all."""
    before = await _audits(app)
    headers = {**_read_headers(grant=task_grant(TASK, INV)), "Content-Type": "application/json"}
    r = await client.post("/v1/search", content=content, headers=headers)
    _assert_schema_invalid(r, loc)
    assert "inv_bad id!" not in r.text
    assert await _audits(app) == before


async def test_search_malformed_body_matches_route_validation_response(
    client: httpx.AsyncClient, seeded: Seeded
) -> None:
    """Same status, code and detail as a body that fails the route's own model validation."""
    headers = _read_headers(grant=task_grant(TASK, INV))
    route = await client.post(
        "/v1/search", json={"investigation_id": INV, "limit": 0}, headers=headers
    )
    ours = await client.post("/v1/search", json={"investigation_id": 42}, headers=headers)
    keep = ("status", "code", "detail", "title")
    assert {k: ours.json().get(k) for k in keep} == {k: route.json().get(k) for k in keep}


async def test_context_invalid_path_investigation_422_without_audit(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    before = await _audits(app)
    r = await client.get(
        "/v1/investigations/inv_bad!/context", headers=_read_headers(grant=task_grant(TASK, INV))
    )
    _assert_schema_invalid(r, ["path", "id"])
    assert await _audits(app) == before


async def test_graph_read_by_analysis_still_policy_denied(
    client: httpx.AsyncClient, seeded: Seeded
) -> None:
    """The grant never widens the allowlist: analysis may not read the graph view at all."""
    r = await client.get(
        f"/v1/investigations/{INV}/graph", headers=_read_headers(grant=task_grant(TASK, INV))
    )
    assert r.status_code == 403


# --- submit --------------------------------------------------------------------------------------


async def _assessments(app: FastAPI) -> int:
    [row] = await read(app, "OPTIONAL MATCH (a:Assessment) RETURN count(a) AS c")
    return row["c"]


async def test_assessment_without_grant_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    await retrieve(client)
    r = await client.post(URL, json=assessment_body([seeded.f1]), headers=BEARER)
    _assert_forbidden(r)
    _assert_denied_once(await _denials(app), "assessments.create")
    assert await _assessments(app) == 0


async def test_assessment_grant_mismatch_body_task_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    await retrieve(client)
    headers = {**BEARER, TASK_GRANT_HEADER: task_grant("tsk_other_task", INV)}
    r = await client.post(URL, json=assessment_body([seeded.f1]), headers=headers)
    _assert_forbidden(r)
    _assert_denied_once(await _denials(app), "assessments.create")
    assert await _assessments(app) == 0


async def test_assessment_grant_for_other_investigation_404(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    await retrieve(client)
    headers = {**BEARER, TASK_GRANT_HEADER: task_grant(TASK, INV_B)}
    r = await client.post(URL, json=assessment_body([seeded.f1]), headers=headers)
    assert r.status_code == 404, r.text
    _assert_denied_once(await _denials(app), "assessments.create")
    assert await _assessments(app) == 0


async def test_assessment_expired_or_tampered_grant_403(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    await retrieve(client)
    expired = task_grant(TASK, INV, exp=datetime.now(UTC) - timedelta(seconds=1))
    for bad in (expired, _tampered(task_grant(TASK, INV))):
        r = await client.post(
            URL, json=assessment_body([seeded.f1]), headers={**BEARER, TASK_GRANT_HEADER: bad}
        )
        _assert_forbidden(r)
    assert await _assessments(app) == 0


async def test_valid_grant_reads_and_submits(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    grant = task_grant(TASK, INV)
    r = await client.get(CONTEXT, headers=_read_headers(grant=grant))
    assert r.status_code == 200, r.text
    r = await client.post(
        URL, json=assessment_body([seeded.f1]), headers={**BEARER, TASK_GRANT_HEADER: grant}
    )
    assert r.status_code == 201, r.text
    assert await _denials(app) == []


# --- other callers, startup, secrecy -------------------------------------------------------------


async def test_orchestrator_unaffected_by_grant(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded
) -> None:
    for extra in ({}, {TASK_GRANT_HEADER: "garbage"}, {TASK_GRANT_HEADER: task_grant(TASK, INV_B)}):
        r = await client.get(CONTEXT, headers={**ORCH, **extra})
        assert r.status_code == 200, r.text
    assert await _denials(app) == []


def test_startup_fails_without_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_TASK_GRANT_SECRET", raising=False)
    kw: dict[str, Any] = {"service_token": "c" * 40, "relate_store_path": tmp_path / "store"}
    with pytest.raises(ValidationError):
        ContextServiceSettings(**kw)
    monkeypatch.setenv("NEXUS_TASK_GRANT_SECRET", "")
    with pytest.raises(ValidationError):
        ContextServiceSettings(**kw)
    monkeypatch.setenv("NEXUS_TASK_GRANT_SECRET", "x" * 31)  # one short of the floor
    with pytest.raises(ValidationError):
        ContextServiceSettings(**kw)
    monkeypatch.setenv("NEXUS_TASK_GRANT_SECRET", "x" * 32)
    assert ContextServiceSettings(**kw).task_grant_secret.get_secret_value() == "x" * 32
    monkeypatch.setenv("NEXUS_TASK_GRANT_SECRET", TASK_GRANT_SECRET)
    settings = ContextServiceSettings(**kw)
    assert settings.task_grant_secret.get_secret_value() == TASK_GRANT_SECRET
    assert TASK_GRANT_SECRET not in repr(settings)


async def test_rejection_never_logs_token_or_secret(
    client: httpx.AsyncClient, app: FastAPI, seeded: Seeded, caplog: pytest.LogCaptureFixture
) -> None:
    bad = _tampered(task_grant(TASK, INV))
    with caplog.at_level(logging.DEBUG):
        r = await client.get(CONTEXT, headers=_read_headers(grant=bad))
    _assert_forbidden(r)
    assert bad not in caplog.text and bad not in r.text
    assert TASK_GRANT_SECRET not in caplog.text and TASK_GRANT_SECRET not in r.text
