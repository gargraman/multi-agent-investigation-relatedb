"""Client for the Context Service calls an agent makes (spec §8.5, §12.3).

- ``POST /v1/findings:batch`` (S2 FR-032), ``POST /v1/assessments`` (S4b FR-302) and
  ``GET /v1/investigations/{id}/context`` (S4b FR-301a) share one retry layer: up to ``retries``
  extra attempts on connect error / timeout / 5xx, with the same body (idempotent on
  ``task_id``).
- Submit outcomes (batch and assessment alike):
  - 201/200 → committed ids (``finding_ids`` / ``assessment_id``);
  - 409 ``already_committed`` → the committed ids carried by the problem (COMPLETED);
  - 409 ``investigation_cancelled`` → ``cancelled=True`` (the runner ends the attempt CANCELED);
  - retries exhausted → FAILED(``context_unavailable``);
  - assessment 422 ``unknown_finding_reference`` → FAILED(``unknown_finding_reference``);
  - any other 4xx → FAILED(``submission_rejected``).
- ``get_context`` raises :class:`ContextUnavailable` when retries are exhausted and
  :class:`ContextRefused` on a 4xx (403 bad grant, 404 unknown/other investigation).
- The analysis caller sends ``X-Nexus-Task-Id`` (reads) and ``X-Nexus-Task-Grant``; the grant is
  never logged.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx
from pydantic import ValidationError

from nexus_contracts.api.assessments import AssessmentSubmission, AssessmentSubmissionResponse
from nexus_contracts.api.context import InvestigationContext
from nexus_contracts.api.errors import ErrorCode
from nexus_contracts.api.findings import (
    AlreadyCommittedProblem,
    FindingBatchRequest,
    FindingBatchResponse,
)
from nexus_contracts.api.problem import ProblemDetails
from nexus_contracts.common import AssessmentId
from nexus_shared.security import TASK_GRANT_HEADER, TASK_ID_HEADER

log = logging.getLogger(__name__)

BATCH_PATH = "/v1/findings:batch"
ASSESSMENTS_PATH = "/v1/assessments"
CONTEXT_PATH = "/v1/investigations/{id}/context"


@dataclass(frozen=True)
class SubmitResult:
    finding_ids: list[str]
    error: ErrorCode | None = None
    already_committed: bool = False
    cancelled: bool = False  # 409 investigation_cancelled: the investigation was fenced (S3)
    assessment_id: str | None = None  # POST /v1/assessments only (S4b)


class ContextUnavailable(Exception):
    """``GET /context`` failed on connect error / timeout / 5xx after the retry layer."""


class ContextRefused(Exception):
    """``GET /context`` answered 4xx (403 bad grant, 404 unknown or other investigation)."""

    def __init__(self, status: int) -> None:
        super().__init__(f"context read refused: {status}")
        self.status = status


class _AssessmentAlreadyCommitted(ProblemDetails):
    """409 ``already_committed`` from ``POST /v1/assessments``: the committed ``assessment_id``
    rides as an RFC 7807 extension member (context-service ``submit_assessment``)."""

    assessment_id: AssessmentId


def _grant_headers(grant: str | None) -> dict[str, str]:
    return {TASK_GRANT_HEADER: grant} if grant else {}


class _BoundContextReader:
    """:class:`~nexus_shared.agent.spec.ContextReader` for one task."""

    def __init__(
        self, client: ContextServiceClient, investigation_id: str, task_id: str, grant: str | None
    ) -> None:
        self._client = client
        self._investigation_id = investigation_id
        self._task_id = task_id
        self._grant = grant

    async def get_context(self) -> InvestigationContext:
        return await self._client.get_context(
            self._investigation_id, task_id=self._task_id, grant=self._grant
        )


class ContextServiceClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 10.0,
        retries: int = 2,
        backoff_s: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"Bearer {token}"},
        )
        self.retries = retries
        self.backoff_s = backoff_s

    @property
    def http(self) -> httpx.AsyncClient:
        return self._client

    async def aclose(self) -> None:
        await self._client.aclose()

    def reader(self, investigation_id: str, task_id: str, grant: str | None) -> _BoundContextReader:
        """A ``ContextReader`` bound to one task (the runner hands it to ``spec.run``)."""
        return _BoundContextReader(self, investigation_id, task_id, grant)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json: object | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response | None:
        """The retry layer: the response, or ``None`` once connect error / 5xx used up every
        try. The same ``json`` body is resent on each try."""
        for attempt in range(self.retries + 1):
            if attempt:
                await asyncio.sleep(self.backoff_s * attempt)
            try:
                resp = await self._client.request(method, path, json=json, headers=headers)
            except httpx.TransportError as exc:
                log.warning(
                    "context service unreachable",
                    extra={"error_type": type(exc).__name__, "try": attempt + 1},
                )
                continue
            if resp.status_code >= 500:
                log.warning("context service 5xx", extra={"status": resp.status_code})
                continue
            return resp
        return None

    async def submit_batch(self, batch: FindingBatchRequest) -> SubmitResult:
        resp = await self._send("POST", BATCH_PATH, json=batch.model_dump(mode="json"))
        if resp is None:
            return SubmitResult([], ErrorCode.CONTEXT_UNAVAILABLE)
        return self._interpret(resp)

    async def submit_assessment(
        self, body: AssessmentSubmission, *, grant: str | None
    ) -> SubmitResult:
        resp = await self._send(
            "POST",
            ASSESSMENTS_PATH,
            json=body.model_dump(mode="json"),
            headers=_grant_headers(grant),
        )
        if resp is None:
            return SubmitResult([], ErrorCode.CONTEXT_UNAVAILABLE)
        return self._interpret_assessment(resp)

    async def get_context(
        self, investigation_id: str, *, task_id: str, grant: str | None
    ) -> InvestigationContext:
        resp = await self._send(
            "GET",
            CONTEXT_PATH.format(id=investigation_id),
            headers={TASK_ID_HEADER: task_id, **_grant_headers(grant)},
        )
        if resp is None:
            raise ContextUnavailable("context service unavailable")
        if resp.status_code >= 400:
            log.warning("context read refused", extra={"status": resp.status_code})
            raise ContextRefused(resp.status_code)
        try:
            return InvestigationContext.model_validate(resp.json())
        except (ValueError, ValidationError) as exc:
            log.error("unparseable context response", extra={"status": resp.status_code})
            raise ContextUnavailable("unparseable context response") from exc

    @staticmethod
    def _interpret_assessment(resp: httpx.Response) -> SubmitResult:
        status = resp.status_code
        try:
            if status in (200, 201):
                created = AssessmentSubmissionResponse.model_validate(resp.json())
                return SubmitResult([], assessment_id=created.assessment_id)
            if status == 409:
                problem = ProblemDetails.model_validate(resp.json())
                if problem.code == ErrorCode.ALREADY_COMMITTED:
                    committed = _AssessmentAlreadyCommitted.model_validate(resp.json())
                    return SubmitResult(
                        [], assessment_id=committed.assessment_id, already_committed=True
                    )
                if problem.code == ErrorCode.INVESTIGATION_CANCELLED:
                    return SubmitResult([], ErrorCode.INVESTIGATION_CANCELLED, cancelled=True)
            if status == 422:
                problem = ProblemDetails.model_validate(resp.json())
                if problem.code == ErrorCode.UNKNOWN_FINDING_REFERENCE:
                    log.warning("assessment cites unknown findings", extra={"status": status})
                    return SubmitResult([], ErrorCode.UNKNOWN_FINDING_REFERENCE)
        except (ValueError, ValidationError):
            log.error("unparseable context service response", extra={"status": status})
        log.warning("assessment rejected", extra={"status": status})
        return SubmitResult([], ErrorCode.SUBMISSION_REJECTED)

    @staticmethod
    def _interpret(resp: httpx.Response) -> SubmitResult:
        status = resp.status_code
        try:
            if status in (200, 201):
                return SubmitResult(FindingBatchResponse.model_validate(resp.json()).finding_ids)
            if status == 409:
                problem = ProblemDetails.model_validate(resp.json())
                if problem.code == ErrorCode.ALREADY_COMMITTED:
                    committed = AlreadyCommittedProblem.model_validate(resp.json())
                    return SubmitResult(committed.finding_ids, already_committed=True)
                if problem.code == ErrorCode.INVESTIGATION_CANCELLED:
                    return SubmitResult([], ErrorCode.INVESTIGATION_CANCELLED, cancelled=True)
        except (ValueError, ValidationError):
            log.error("unparseable context service response", extra={"status": status})
        log.warning("batch rejected", extra={"status": status})
        return SubmitResult([], ErrorCode.SUBMISSION_REJECTED)
