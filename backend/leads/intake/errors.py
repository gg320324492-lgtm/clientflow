"""Typed intake failures mapped to stable API problem responses (CF-021).

The API layer translates these into ``application/problem+json``. Messages are
generic on purpose: a caller must never learn whether an endpoint exists, which
credential check failed internally, or any tenant identifier.
"""

from __future__ import annotations


class WebhookIntakeError(Exception):
    """A request that the intake pipeline rejects before acceptance."""

    status_code: int = 400
    code: str = "webhook_rejected"

    def __init__(self, detail: str, *, code: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if code is not None:
            self.code = code


class UnknownEndpointError(WebhookIntakeError):
    """The endpoint key does not resolve to an active endpoint."""

    status_code = 404
    code = "endpoint_not_found"

    def __init__(self) -> None:
        super().__init__("The webhook endpoint is not available.")


class EndpointUnavailableError(WebhookIntakeError):
    """The endpoint exists but its server-side configuration is incomplete."""

    status_code = 503
    code = "endpoint_unavailable"

    def __init__(self) -> None:
        super().__init__("The webhook endpoint is not available.")


class MissingCredentialsError(WebhookIntakeError):
    """Required authentication headers are absent."""

    status_code = 401
    code = "missing_credentials"

    def __init__(self, detail: str = "Webhook credentials are required.") -> None:
        super().__init__(detail)


class InvalidSignatureError(WebhookIntakeError):
    """The HMAC signature does not match the raw body."""

    status_code = 401
    code = "invalid_signature"

    def __init__(self) -> None:
        super().__init__("The webhook signature is invalid.")


class InvalidCredentialsError(WebhookIntakeError):
    """The bearer token does not match the stored digest."""

    status_code = 401
    code = "invalid_credentials"

    def __init__(self) -> None:
        super().__init__("The webhook credentials are invalid.")


class ExpiredTimestampError(WebhookIntakeError):
    """The signed timestamp is outside the accepted replay window."""

    status_code = 401
    code = "timestamp_expired"

    def __init__(self) -> None:
        super().__init__("The webhook timestamp is outside the accepted window.")


class ReplayedRequestError(WebhookIntakeError):
    """An identical signed delivery was already accepted inside the window."""

    status_code = 409
    code = "replayed_request"

    def __init__(self) -> None:
        super().__init__("This webhook delivery has already been received.")


class PayloadTooLargeError(WebhookIntakeError):
    """The request body exceeds the configured limit."""

    status_code = 413
    code = "payload_too_large"

    def __init__(self) -> None:
        super().__init__("The webhook payload is too large.")


class UnsupportedMediaTypeError(WebhookIntakeError):
    """The request is not ``application/json``."""

    status_code = 415
    code = "unsupported_media_type"

    def __init__(self) -> None:
        super().__init__("The webhook payload must be application/json.")


class InvalidPayloadError(WebhookIntakeError):
    """The body is not valid JSON or does not match the inbound schema."""

    status_code = 422
    code = "invalid_payload"

    def __init__(self, detail: str = "The webhook payload is invalid.") -> None:
        super().__init__(detail)


class RateLimitedError(WebhookIntakeError):
    """The endpoint exceeded its accepted delivery rate."""

    status_code = 429
    code = "rate_limited"

    def __init__(self) -> None:
        super().__init__("Too many webhook deliveries for this endpoint.")


class EventPersistenceError(WebhookIntakeError):
    """The source event and its outbox row could not be committed together.

    The message is deliberately generic: callers must not learn whether the
    failure was a constraint conflict, an unavailable database or an outbox
    insert problem. Identity conflicts raise their own typed error (CF-023).
    """

    status_code = 503
    code = "event_persistence_failed"

    def __init__(self) -> None:
        super().__init__("The event could not be durably accepted.")


class MissingIdempotencyKeyError(WebhookIntakeError):
    """The delivery carries no stable source event identity (CF-023).

    Header-mode endpoints require ``Idempotency-Key``; payload-field endpoints
    require a non-empty value at the configured JSON path. The API contract
    names this failure ``422 IDEMPOTENCY_KEY_REQUIRED``.
    """

    status_code = 422
    code = "IDEMPOTENCY_KEY_REQUIRED"

    def __init__(self) -> None:
        super().__init__("A stable source event identity is required.")


class InvalidIdempotencyKeyError(WebhookIntakeError):
    """The supplied identity cannot be stored as a bounded key (CF-023)."""

    status_code = 422
    code = "invalid_idempotency_key"

    def __init__(self) -> None:
        super().__init__("The source event identity is invalid.")


class IdempotencyKeyConflictError(WebhookIntakeError):
    """The same identity was already accepted with a different fingerprint.

    This is a conflict, not a duplicate: the caller reused an idempotency key
    for a genuinely different delivery. No new event, outbox row or lead is
    created. The API contract names this failure ``409 IDEMPOTENCY_KEY_CONFLICT``.
    """

    status_code = 409
    code = "IDEMPOTENCY_KEY_CONFLICT"

    def __init__(self) -> None:
        super().__init__("This idempotency key was already used with a different payload.")
