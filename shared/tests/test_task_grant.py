"""Signed task grant: mint / verify (S4b FR-350)."""

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta, timezone

import pytest

from nexus_shared.task_grant import Grant, GrantInvalid, mint, verify

SECRET = b"nexus-dev-task-grant-secret-not-for-prod"
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
EXP = NOW + timedelta(seconds=300)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _token() -> str:
    return mint(SECRET, task_id="tsk_a", investigation_id="inv_a", exp=EXP)


def _reason(token: str, secret: bytes = SECRET, now: datetime = NOW) -> str:
    with pytest.raises(GrantInvalid) as exc:
        verify(secret, token, now=now)
    return exc.value.reason


def test_roundtrip() -> None:
    token = _token()
    assert verify(SECRET, token, now=NOW) == Grant(
        task_id="tsk_a", investigation_id="inv_a", exp=EXP
    )
    payload_part, sig_part = token.split(".")
    payload = _unb64(payload_part)
    # canonical JSON: sorted keys, no whitespace, exp as an ISO-8601 UTC string
    assert json.loads(payload) == {
        "exp": "2026-11-28T12:05:00Z",
        "investigation_id": "inv_a",
        "task_id": "tsk_a",
    }
    assert payload == (
        b'{"exp":"2026-11-28T12:05:00Z","investigation_id":"inv_a","task_id":"tsk_a"}'
    )
    assert _unb64(sig_part) == hmac.new(SECRET, payload, hashlib.sha256).digest()


def test_mint_normalises_exp_to_utc() -> None:
    other_tz = EXP.astimezone(timezone(timedelta(hours=5, minutes=30)))
    token = mint(SECRET, task_id="tsk_a", investigation_id="inv_a", exp=other_tz)
    assert token == _token()
    assert verify(SECRET, token, now=NOW).exp == EXP


def test_tampered_payload() -> None:
    _, sig = _token().split(".")
    forged = _b64(b'{"exp":"2026-11-28T12:05:00Z","investigation_id":"inv_b","task_id":"tsk_a"}')
    assert _reason(f"{forged}.{sig}") == "signature"


def test_tampered_signature() -> None:
    payload, sig = _token().split(".")
    raw = bytearray(_unb64(sig))
    raw[0] ^= 0x01
    assert _reason(f"{payload}.{_b64(bytes(raw))}") == "signature"


def test_expired() -> None:
    token = _token()
    assert _reason(token, now=EXP) == "expired"  # now >= exp
    assert _reason(token, now=EXP + timedelta(seconds=1)) == "expired"
    assert verify(SECRET, token, now=EXP - timedelta(microseconds=1)).task_id == "tsk_a"


@pytest.mark.parametrize(
    "token",
    [
        "",
        "abc",
        "a.b.c",
        ".",
        "abc.",
        ".abc",
        "ab$c.def",
        "abc.de+f",
        "abc.de/f",
        "abc=.def",
        " abc.def",
        "abc.def\n",
        "abc.def ",
    ],
)
def test_malformed(token: str) -> None:
    assert _reason(token) == "malformed"


@pytest.mark.parametrize("suffix", ["\n", "\r\n", " "])
def test_valid_token_with_trailing_whitespace_is_malformed(suffix: str) -> None:
    assert _reason(_token() + suffix) == "malformed"


def test_signed_garbage_payload_is_malformed() -> None:
    """A valid signature over a payload that is not a grant (only possible with the secret)."""
    for payload in (
        b"not json",
        b"[]",
        b'{"task_id":"tsk_a"}',
        b'{"exp":"x","investigation_id":"i","task_id":"t"}',
        b'{"exp":"2026-11-28T12:05:00","investigation_id":"i","task_id":"t"}',  # naive exp
    ):
        sig = hmac.new(SECRET, payload, hashlib.sha256).digest()
        assert _reason(f"{_b64(payload)}.{_b64(sig)}") == "malformed"


def test_wrong_secret() -> None:
    assert _reason(_token(), secret=b"another-secret-of-sufficient-length!!") == "signature"


def test_grant_invalid_message_carries_no_token() -> None:
    token = _token()
    with pytest.raises(GrantInvalid) as exc:
        verify(SECRET, token, now=EXP)
    assert token not in str(exc.value)
    assert SECRET.decode() not in str(exc.value)
