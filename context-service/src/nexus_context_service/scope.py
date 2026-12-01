"""Read scope: what a read caller may see, resolved once per request (S4a FR-201..206).

``read_scope(op)`` wraps :func:`authorize` and turns the caller's policy clearance into a
:class:`ReadScope` that every read query is parameterised with (``$max_rank``, ``$trusted_only``).
The analysis-agent additionally reads *trusted* findings only and must name the task the read is
for (``X-Nexus-Task-Id``): the retrieval receipt is keyed on it (FR-204). Every other caller
ignores that header.

S4b FR-351: the analysis-agent must also present a signed task grant (``X-Nexus-Task-Grant``,
:mod:`nexus_shared.task_grant`) bound to that task and to the investigation it reads or submits
to. :func:`check_task_grant` is the one check; ``read_scope`` and ``POST /v1/assessments`` call it.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError

from nexus_context_service.auth import authorize
from nexus_context_service.errors import ProblemError
from nexus_context_service.lane import LaneUnavailable
from nexus_context_service.policy import Policy
from nexus_context_service.queries.context import TRUSTED_STATUSES
from nexus_context_service.repository import AuditContext, GraphRepository
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.common import InvestigationId, TaskId
from nexus_shared.security import TASK_GRANT_HEADER, TASK_ID_HEADER
from nexus_shared.task_grant import GrantInvalid, verify

ANALYSIS_AGENT = "analysis-agent"

log = logging.getLogger(__name__)

_TASK_ID = TypeAdapter(TaskId)
_INVESTIGATION_ID = TypeAdapter(InvestigationId)
_NOT_AN_OBJECT = "Input should be a valid dictionary or object to extract fields from"


@dataclass(frozen=True)
class ReadScope:
    audit: AuditContext
    max_rank: int  # highest classification rank the caller may read
    trusted_only: bool  # True: only ACTIVE / DISPUTED findings are visible at all
    task_id: str | None  # receipt key; analysis-agent reads only

    def query_params(self) -> dict[str, Any]:
        """The parameters every scoped read query binds (``queries.context`` predicates)."""
        return {
            "max_rank": self.max_rank,
            "trusted_only": self.trusted_only,
            "trusted_statuses": list(TRUSTED_STATUSES),
        }


async def check_task_grant(
    request: Request,
    audit: AuditContext,
    operation: str,
    *,
    task_id: str,
    investigation_id: str,
) -> None:
    """Raise unless the request carries a valid grant for ``task_id`` in ``investigation_id``.

    Missing, malformed, tampered, expired or another task's grant: 403 ``forbidden``. A grant for
    another investigation: the same 404 as an unknown investigation (S4a: 404, never 403, outside
    the caller's scope). Either way a ``DENIED`` audit event is written in its own lane run with
    ``investigation_id`` as the only id. The token and the secret are never logged or echoed."""
    settings = request.app.state.settings
    token = request.headers.get(TASK_GRANT_HEADER)
    reason: str | None = None
    if not token:
        reason = "missing"
    else:
        try:
            grant = verify(
                settings.task_grant_secret.get_secret_value().encode(),
                token,
                now=datetime.now(UTC),
            )
        except GrantInvalid as exc:
            reason = exc.reason
        else:
            if grant.investigation_id != investigation_id:
                reason = "investigation"
            elif grant.task_id != task_id:
                reason = "task"
    if reason is None:
        return
    repo: GraphRepository = request.app.state.repository
    try:
        await repo.record_denial(audit, operation, investigation_id)
    except LaneUnavailable:
        log.warning("denial not audited: store not ready", extra={"op": operation})
    log.warning("task grant rejected", extra={"op": operation, "reason": reason})
    if reason == "investigation":
        raise ProblemError(404, "investigation not found")
    raise ProblemError(403, "forbidden", code=ErrorCode.FORBIDDEN)


async def _target_investigation(request: Request) -> str:
    """The investigation a read is for, validated before it can become an audit target: the
    ``{id}`` path parameter, else the JSON body's ``investigation_id`` (``POST /v1/search``;
    FastAPI has already read and cached the body).

    Invalid, missing or non-string: the same 422 the route's own validation returns
    (``RequestValidationError``), raised before any audit row is written."""
    if "id" in request.path_params:
        loc: tuple[str, ...] = ("path", "id")
        raw: Any = request.path_params["id"]
    else:
        loc = ("body", "investigation_id")
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise RequestValidationError(
                [
                    {
                        "type": "model_attributes_type",
                        "loc": ("body",),
                        "msg": _NOT_AN_OBJECT,
                    }
                ]
            )
        if "investigation_id" not in body:
            raise RequestValidationError([{"type": "missing", "loc": loc, "msg": "Field required"}])
        raw = body["investigation_id"]
    try:
        return _INVESTIGATION_ID.validate_python(raw)
    except ValidationError as exc:
        raise RequestValidationError(
            [{"type": e["type"], "loc": loc, "msg": e["msg"]} for e in exc.errors()]
        ) from None


def read_scope(operation: str) -> Callable[[Request], Awaitable[ReadScope]]:
    """FastAPI dependency: ``authorize(operation)`` plus the caller's :class:`ReadScope`."""
    authorizer = authorize(operation)

    async def _dep(request: Request) -> ReadScope:
        audit = await authorizer(request)
        policy: Policy = request.app.state.policy
        max_rank = policy.read_rank(audit.caller)
        if audit.caller != ANALYSIS_AGENT:
            return ReadScope(audit=audit, max_rank=max_rank, trusted_only=False, task_id=None)
        raw = request.headers.get(TASK_ID_HEADER)
        try:
            task_id = _TASK_ID.validate_python(raw)
        except ValidationError as exc:
            raise ProblemError(
                400,
                f"{TASK_ID_HEADER} header is required and must be a task id",
                code=ErrorCode.SCHEMA_INVALID,
            ) from exc
        await check_task_grant(
            request,
            audit,
            operation,
            task_id=task_id,
            investigation_id=await _target_investigation(request),
        )
        return ReadScope(audit=audit, max_rank=max_rank, trusted_only=True, task_id=task_id)

    return _dep
