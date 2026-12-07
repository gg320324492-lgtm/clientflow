"""SparkPost payload building and response mapping (CF-063).

Everything provider-specific stays here: the request payload shape, the
transmission response fields and the delivery-event vocabulary. The adapter
converts mappings into the neutral DTOs at this boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from backend.integrations.email.dto import (
    DeliveryState,
    EmailDeliveryStatus,
    EmailSendRequest,
    EmailSendResult,
)
from backend.integrations.email.errors import (
    EmailMappingError,
    EmailOperation,
    EmailPermanentError,
)

_ACCEPTED_EVENTS = frozenset({"injection", "generation"})
_DELIVERED_EVENTS = frozenset({"delivery"})
_DEFERRED_EVENTS = frozenset({"delay", "deferred"})
_BOUNCED_EVENTS = frozenset({"bounce", "out_of_band"})
_REJECTED_EVENTS = frozenset({"policy_rejection", "generation_rejection"})


def _address_field(email: str, name: str | None) -> dict[str, object]:
    field: dict[str, object] = {"email": email}
    if name:
        field["name"] = name
    return field


def build_transmission_payload(request: EmailSendRequest) -> dict[str, object]:
    """Translate one neutral request into a SparkPost transmission payload."""
    content: dict[str, object] = {
        "from": _address_field(request.sender.email, request.sender.name),
        "subject": request.subject,
        "text": request.text_body,
    }
    if request.html_body is not None:
        content["html"] = request.html_body
    if request.reply_to is not None:
        content["reply_to"] = request.reply_to.email
    if request.headers:
        content["headers"] = dict(request.headers)

    recipient: dict[str, object] = {
        "address": _address_field(request.recipient.email, request.recipient.name),
    }
    if request.tags:
        recipient["tags"] = list(request.tags)

    return {
        "content": content,
        "recipients": [recipient],
        "options": {"transactional": request.transactional},
    }


def _non_negative_int(
    value: object,
    *,
    field: str,
    operation: EmailOperation,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        msg = f"SparkPost response field {field!r} is missing or invalid."
        raise EmailMappingError(msg, operation=operation)
    return value


def map_send_response(
    response: Mapping[str, object],
    *,
    accepted_at: datetime,
) -> EmailSendResult:
    """Map a successful transmission response to :class:`EmailSendResult`."""
    results = response.get("results")
    if not isinstance(results, Mapping):
        msg = "SparkPost response has no 'results' object."
        raise EmailMappingError(msg, operation=EmailOperation.SEND_EMAIL)

    message_id = results.get("id")
    if not isinstance(message_id, str) or not message_id:
        msg = "SparkPost response has no message id."
        raise EmailMappingError(msg, operation=EmailOperation.SEND_EMAIL)

    rejected = _non_negative_int(
        results.get("total_rejected_recipients", 0),
        field="rejected",
        operation=EmailOperation.SEND_EMAIL,
    )
    accepted = _non_negative_int(
        results.get("total_accepted_recipients", 0),
        field="accepted",
        operation=EmailOperation.SEND_EMAIL,
    )
    if rejected and not accepted:
        raise EmailPermanentError(
            "Email provider permanently rejected the message "
            "(invalid recipient or suppressed address).",
            operation=EmailOperation.SEND_EMAIL,
        )

    return EmailSendResult(
        provider_message_id=message_id,
        state=DeliveryState.ACCEPTED,
        accepted_at=accepted_at,
    )


def _state_from_event(event_type: object) -> DeliveryState:
    if not isinstance(event_type, str):
        return DeliveryState.UNKNOWN
    normalized = event_type.strip().lower()
    if normalized in _ACCEPTED_EVENTS:
        return DeliveryState.ACCEPTED
    if normalized in _DELIVERED_EVENTS:
        return DeliveryState.DELIVERED
    if normalized in _DEFERRED_EVENTS:
        return DeliveryState.DEFERRED
    if normalized in _BOUNCED_EVENTS:
        return DeliveryState.BOUNCED
    if normalized in _REJECTED_EVENTS:
        return DeliveryState.REJECTED
    return DeliveryState.UNKNOWN


def map_delivery_response(
    response: Mapping[str, object],
    *,
    provider_message_id: str,
    checked_at: datetime,
) -> EmailDeliveryStatus:
    """Map a delivery-status document (or message-events response) to a DTO.

    Two synthetic shapes are accepted, both produced inside this package:

    * ``{"message_id": ..., "state": "delivered"}`` — a compact status document;
    * ``{"results": [{"message_id": ..., "events": [{"type": "delivery"}]}]}``
      — a SparkPost message-events style response.
    """
    if "state" in response:
        state = _state_from_event(response.get("state"))
        message_id = response.get("message_id", provider_message_id)
        if not isinstance(message_id, str) or not message_id:
            msg = "SparkPost delivery response has an invalid message id."
            raise EmailMappingError(msg, operation=EmailOperation.GET_DELIVERY_STATUS)
        return EmailDeliveryStatus(
            provider_message_id=message_id,
            state=state,
            checked_at=checked_at,
        )

    results = response.get("results")
    if not isinstance(results, list) or not results:
        msg = "SparkPost delivery response has no results."
        raise EmailMappingError(msg, operation=EmailOperation.GET_DELIVERY_STATUS)
    first = results[0]
    if not isinstance(first, Mapping):
        msg = "SparkPost delivery result is not an object."
        raise EmailMappingError(msg, operation=EmailOperation.GET_DELIVERY_STATUS)

    message_id = first.get("message_id", provider_message_id)
    if not isinstance(message_id, str) or not message_id:
        msg = "SparkPost delivery result has an invalid message id."
        raise EmailMappingError(msg, operation=EmailOperation.GET_DELIVERY_STATUS)

    events = first.get("events")
    state = DeliveryState.UNKNOWN
    if isinstance(events, list) and events:
        latest = events[-1]
        if isinstance(latest, Mapping):
            state = _state_from_event(latest.get("type"))
        else:
            state = _state_from_event(latest)

    return EmailDeliveryStatus(
        provider_message_id=message_id,
        state=state,
        checked_at=checked_at,
    )


__all__ = [
    "build_transmission_payload",
    "map_delivery_response",
    "map_send_response",
]
