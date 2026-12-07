"""Normalized provider event envelope and idempotency fingerprint (CF-108).

Provider-specific payload translation belongs to a relay/adapter, not to this
module. The ingress route accepts one provider-neutral envelope:

``event_id``
    The provider's stable delivery id. Required and bounded.
``event_type``
    One of ``delivery`` / ``bounce`` / ``complaint`` / ``unsubscribe``.
``recipient``
    Required for the three suppression-bearing types; optional for a plain
    delivery event.
``delivery_state``
    Optional explicit provider-neutral state. When absent it is derived from
    the event type.
``occurred_at``
    Optional provider-side event time; accepted but never trusted for
    suppression timing (the server receipt time is used).

The fingerprint is a SHA-256 digest of the *normalized content* excluding the
provider event id. That makes two deliveries of the same content duplicates
even if the provider re-issued an id, while a changed content under the same
id is detectable as a conflict. The raw payload digest is stored separately
for audit.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from backend.communication.models import (
    SuppressionReason,
    WebhookDeliveryState,
    WebhookEventType,
)
from backend.communication.suppression import normalize_recipient_identifier
from backend.communication.webhooks.errors import WebhookPayloadError


def _require_aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value


class WebhookEventEnvelope(BaseModel):
    """The provider-neutral delivery event accepted by the ingress route."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1, max_length=200)
    event_type: WebhookEventType
    recipient: str | None = Field(default=None, max_length=320)
    delivery_state: WebhookDeliveryState | None = None
    occurred_at: datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_non_object(cls, value: object) -> object:
        if not isinstance(value, dict):
            raise ValueError("a JSON object is required")
        return value

    @model_validator(mode="after")
    def _normalize(self) -> WebhookEventEnvelope:
        event_id = self.event_id.strip()
        if not event_id:
            raise ValueError("event_id must not be blank")
        if any(ord(char) < 32 for char in event_id):
            raise ValueError("event_id contains control characters")
        object.__setattr__(self, "event_id", event_id)

        if self.recipient is not None:
            object.__setattr__(
                self,
                "recipient",
                normalize_recipient_identifier(self.recipient),
            )
        if suppression_reason_for(self.event_type) is not None and self.recipient is None:
            raise ValueError("recipient is required for this event type")

        if self.occurred_at is not None:
            _require_aware(self.occurred_at, "occurred_at")
            object.__setattr__(self, "occurred_at", self.occurred_at.astimezone(UTC))

        if self.delivery_state is None:
            object.__setattr__(
                self,
                "delivery_state",
                DEFAULT_DELIVERY_STATE[self.event_type],
            )
        return self


DEFAULT_DELIVERY_STATE: dict[WebhookEventType, WebhookDeliveryState] = {
    WebhookEventType.DELIVERY: WebhookDeliveryState.DELIVERED,
    WebhookEventType.BOUNCE: WebhookDeliveryState.BOUNCED,
    WebhookEventType.COMPLAINT: WebhookDeliveryState.REJECTED,
    WebhookEventType.UNSUBSCRIBE: WebhookDeliveryState.UNKNOWN,
}

_SUPPRESSION_REASON: dict[WebhookEventType, SuppressionReason | None] = {
    WebhookEventType.DELIVERY: None,
    WebhookEventType.BOUNCE: SuppressionReason.HARD_BOUNCED,
    WebhookEventType.COMPLAINT: SuppressionReason.COMPLAINED,
    WebhookEventType.UNSUBSCRIBE: SuppressionReason.UNSUBSCRIBED,
}


def suppression_reason_for(event_type: WebhookEventType) -> SuppressionReason | None:
    """Map an event type to the suppression it must append, if any."""

    return _SUPPRESSION_REASON[event_type]


def parse_event(raw_body: bytes) -> WebhookEventEnvelope:
    """Validate the raw JSON body without echoing it on failure."""

    if not raw_body:
        raise WebhookPayloadError()
    try:
        decoded = json.loads(raw_body)
    except (UnicodeDecodeError, ValueError) as exc:
        raise WebhookPayloadError() from exc
    try:
        return WebhookEventEnvelope.model_validate(decoded)
    except ValidationError as exc:
        raise WebhookPayloadError() from exc


def payload_digest(raw_body: bytes) -> str:
    """Return the SHA-256 hex digest of the raw request body."""

    return hashlib.sha256(raw_body).hexdigest()


def idempotency_fingerprint(*, provider: str, envelope: WebhookEventEnvelope) -> str:
    """Return the content fingerprint used for duplicate detection.

    The event id is intentionally excluded: the same content redelivered under
    a new provider id is still a duplicate. The recipient is included only as
    part of the hashed input and is never stored on the event row.
    """

    state = envelope.delivery_state
    assert state is not None  # normalized by the envelope validator
    canonical = "\x1f".join(
        (
            provider,
            envelope.event_type.value,
            state.value,
            envelope.recipient or "",
        )
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
