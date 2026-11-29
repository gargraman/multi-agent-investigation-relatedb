"""Signed task grant (S4b FR-350): binds one analysis task to one investigation.

The orchestrator mints a grant when it dispatches an analysis task; the analysis agent forwards it
unchanged on every Context Service call (``X-Nexus-Task-Grant``), and the Context Service verifies
it. Format::

    grant   = base64url(payload) + "." + base64url(HMAC-SHA256(secret, payload))
    payload = canonical_json({task_id, investigation_id, exp})   # exp: ISO-8601 UTC string

base64url is unpadded. The secret is ``NEXUS_TASK_GRANT_SECRET``: never log it, and never put a
token or the secret in an exception message, audit event or span.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from nexus_shared.llm.keys import canonical_json

GrantFailure = Literal["malformed", "signature", "expired"]

_PART = r"[A-Za-z0-9_-]+"
_TOKEN_RE = re.compile(rf"({_PART})\.({_PART})")  # used with fullmatch: no trailing "\n"


class GrantInvalid(Exception):
    """The grant is unusable. ``reason`` is the only detail; it never carries the token."""

    def __init__(self, reason: GrantFailure) -> None:
        super().__init__(f"task grant invalid: {reason}")
        self.reason: GrantFailure = reason


@dataclass(frozen=True)
class Grant:
    task_id: str
    investigation_id: str
    exp: datetime


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _exp_str(exp: datetime) -> str:
    if exp.tzinfo is None:
        raise ValueError("exp must be timezone-aware")
    return exp.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _sign(secret: bytes, payload: bytes) -> bytes:
    return hmac.new(secret, payload, hashlib.sha256).digest()


def mint(secret: bytes, *, task_id: str, investigation_id: str, exp: datetime) -> str:
    payload = canonical_json(
        {"task_id": task_id, "investigation_id": investigation_id, "exp": _exp_str(exp)}
    ).encode("utf-8")
    return f"{_b64encode(payload)}.{_b64encode(_sign(secret, payload))}"


def verify(secret: bytes, token: str, *, now: datetime) -> Grant:
    """Return the grant, or raise :class:`GrantInvalid`.

    Order: shape (``malformed``) -> constant-time signature check (``signature``) -> payload
    parse (``malformed``, reachable only with the secret) -> expiry, ``now >= exp``
    (``expired``)."""
    match = _TOKEN_RE.fullmatch(token)
    if match is None:
        raise GrantInvalid("malformed")
    try:
        payload = _b64decode(match.group(1))
        signature = _b64decode(match.group(2))
    except (binascii.Error, ValueError):
        raise GrantInvalid("malformed") from None
    if not hmac.compare_digest(signature, _sign(secret, payload)):
        raise GrantInvalid("signature")
    try:
        data = json.loads(payload)
        task_id, investigation_id, exp_raw = (
            data["task_id"],
            data["investigation_id"],
            data["exp"],
        )
        if not all(isinstance(v, str) for v in (task_id, investigation_id, exp_raw)):
            raise TypeError
        exp = datetime.fromisoformat(exp_raw)
        if exp.tzinfo is None:
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise GrantInvalid("malformed") from None
    if now >= exp:
        raise GrantInvalid("expired")
    return Grant(task_id=task_id, investigation_id=investigation_id, exp=exp.astimezone(UTC))
