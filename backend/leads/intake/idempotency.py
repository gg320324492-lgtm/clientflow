"""Stable source event identity and duplicate-delivery semantics (CF-023).

Event deduplication is separate from Contact resolution and Lead
deduplication (ADR-004):

- the same endpoint, stable event identity and request fingerprint is one
  source event and returns the existing reference with ``duplicate=True``;
- the same identity with a different fingerprint is a conflict, never a
  silent overwrite or a second enquiry;
- a missing identity is rejected before any persistence happens.

The identity is deliberately bounded because it is stored in the
``lead_source_event.idempotency_key`` column. Fingerprints are supplied by the
caller (the ingress router uses the SHA-256 digest of the raw body) and are
only compared, never parsed.
"""

from __future__ import annotations

from backend.leads.intake.errors import (
    InvalidIdempotencyKeyError,
    MissingIdempotencyKeyError,
)

MAX_EVENT_IDENTITY_LENGTH = 255


def require_event_identity(identity: str | None) -> str:
    """Return a normalized identity or raise the contract's typed failure.

    Whitespace-only values count as missing. Booleans and other non-string
    values never reach this function because extraction already rejects them.
    """
    normalized = identity.strip() if identity is not None else ""
    if not normalized:
        raise MissingIdempotencyKeyError()
    if len(normalized) > MAX_EVENT_IDENTITY_LENGTH:
        raise InvalidIdempotencyKeyError()
    return normalized


def fingerprint_conflicts(existing_fingerprint: str, incoming_fingerprint: str) -> bool:
    """Whether two deliveries for one identity describe different requests."""
    return existing_fingerprint != incoming_fingerprint


__all__ = [
    "MAX_EVENT_IDENTITY_LENGTH",
    "fingerprint_conflicts",
    "require_event_identity",
]
