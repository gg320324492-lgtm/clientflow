"""Provider-neutral webhook credential and signature helpers (CF-021).

Only standard-library primitives are used so the security-critical code stays
small and auditable. Bearer tokens are stored one-way (SHA-256); HMAC signing
keys are never persisted by this module.

The inbound verifier treats the raw request body as the signed message. Callers
must read and verify the body before JSON parsing so that a re-serialized
payload can never change the signed bytes (threat model §4.5).
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from backend.shared.security.tokens import constant_time_compare, hash_token

SIGNATURE_PREFIXES = ("sha256=",)


class WebhookTimestampError(ValueError):
    """The timestamp header is missing, malformed or outside the allowed window."""


def hash_bearer_token(raw_token: str) -> str:
    """Return the at-rest digest for a webhook bearer token."""
    return hash_token(raw_token)


def verify_bearer_token(provided_token: str, stored_hash: str) -> bool:
    """Compare a presented bearer token with its stored one-way digest."""
    if not provided_token or not stored_hash:
        return False
    return constant_time_compare(hash_bearer_token(provided_token), stored_hash)


def sign_hmac_sha256(secret: str, body: bytes) -> str:
    """Return the lowercase hex HMAC-SHA256 of ``body`` under ``secret``."""
    if not secret:
        raise ValueError("A signing secret is required.")
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def normalize_signature(signature: str) -> str:
    """Strip an optional algorithm prefix and normalize hex casing."""
    candidate = signature.strip()
    for prefix in SIGNATURE_PREFIXES:
        if candidate.lower().startswith(prefix):
            candidate = candidate[len(prefix) :]
            break
    return candidate.lower()


def verify_hmac_sha256(secret: str, body: bytes, signature: str) -> bool:
    """Verify a presented ``sha256=<hex>`` signature over the raw body."""
    if not secret or not signature:
        return False
    expected = sign_hmac_sha256(secret, body)
    return constant_time_compare(expected, normalize_signature(signature))


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO 8601 or Unix-seconds timestamp into an aware UTC datetime.

    Raises ``WebhookTimestampError`` for missing or malformed values so callers
    can return one stable error without leaking parser internals.
    """
    raw = value.strip()
    if not raw:
        raise WebhookTimestampError("A webhook timestamp is required.")
    if raw.isdigit() and len(raw) <= 12:
        try:
            return datetime.fromtimestamp(int(raw), tz=UTC)
        except (OverflowError, OSError, ValueError) as exc:  # pragma: no cover - platform guard
            raise WebhookTimestampError("The webhook timestamp is invalid.") from exc
    normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise WebhookTimestampError("The webhook timestamp is invalid.") from exc
    if parsed.tzinfo is None:
        raise WebhookTimestampError("The webhook timestamp must include a timezone.")
    return parsed.astimezone(UTC)


def timestamp_is_fresh(
    timestamp: datetime,
    *,
    now: datetime,
    tolerance: timedelta,
) -> bool:
    """Return whether ``timestamp`` falls inside ``[now - tolerance, now + tolerance]``."""
    if timestamp.tzinfo is None or now.tzinfo is None:
        raise ValueError("Timestamps must be timezone-aware.")
    return abs(now - timestamp) <= tolerance
