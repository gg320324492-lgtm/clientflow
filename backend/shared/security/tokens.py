"""Credential and session helpers shared by identity services and the API.

Only standard-library primitives are used so the security-critical code stays
small and auditable. Bearer tokens leave the process exactly once, to the
client that owns them; the database stores only SHA-256 digests.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Final

SESSION_TOKEN_BYTES: Final = 32
CSRF_TOKEN_BYTES: Final = 32
PKCE_VERIFIER_BYTES: Final = 48
STATE_NONCE_BYTES: Final = 16
STATE_FUTURE_TOLERANCE_SECONDS: Final = 60


class InvalidStateError(ValueError):
    """The OAuth state value is malformed, forged, expired or misbound."""


def generate_token(nbytes: int = SESSION_TOKEN_BYTES) -> str:
    """Return a URL-safe opaque token with at least ``nbytes`` of entropy."""
    return secrets.token_urlsafe(nbytes)


def generate_state_nonce() -> str:
    """Return a single-use nonce embedded in a signed OAuth state value."""
    return generate_token(STATE_NONCE_BYTES)


def hash_token(raw_token: str) -> str:
    """Return the lowercase hex SHA-256 digest used for at-rest storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_compare(left: str, right: str) -> bool:
    """Compare two secrets without leaking their common prefix length."""
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def sign_state(secret: bytes, *, nonce: str, issued_at: int, redirect_uri: str) -> str:
    """Bind a nonce, timestamp and redirect URI into an HMAC-signed state value."""
    payload = json.dumps(
        {"n": nonce, "r": redirect_uri, "t": issued_at},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    body = _b64url_encode(payload)
    signature = hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64url_encode(signature)}"


def verify_state(
    secret: bytes,
    token: str,
    *,
    now: int,
    max_age_seconds: int,
    expected_redirect_uri: str,
) -> None:
    """Validate a state value produced by :func:`sign_state`.

    Raises ``InvalidStateError`` when the signature, age or redirect binding is
    not exactly what this deployment issued.
    """
    try:
        body, encoded_signature = token.split(".", 1)
    except ValueError as exc:
        raise InvalidStateError("malformed state token") from exc

    expected_signature = hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest()
    try:
        signature = _b64url_decode(encoded_signature)
    except (TypeError, ValueError) as exc:
        raise InvalidStateError("malformed state signature") from exc
    if not hmac.compare_digest(signature, expected_signature):
        raise InvalidStateError("state signature mismatch")

    try:
        payload = json.loads(_b64url_decode(body))
    except (TypeError, ValueError) as exc:
        raise InvalidStateError("malformed state payload") from exc
    if not isinstance(payload, dict):
        raise InvalidStateError("malformed state payload")

    issued_at = payload.get("t")
    redirect_uri = payload.get("r")
    if not isinstance(issued_at, int) or not isinstance(redirect_uri, str):
        raise InvalidStateError("malformed state payload")
    if redirect_uri != expected_redirect_uri:
        raise InvalidStateError("state is bound to a different redirect URI")
    if now - issued_at > max_age_seconds:
        raise InvalidStateError("state token has expired")
    if issued_at > now + STATE_FUTURE_TOLERANCE_SECONDS:
        raise InvalidStateError("state token was issued in the future")


def generate_pkce_pair() -> tuple[str, str]:
    """Return a PKCE ``(verifier, S256 challenge)`` pair."""
    verifier = secrets.token_urlsafe(PKCE_VERIFIER_BYTES)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, _b64url_encode(digest)
