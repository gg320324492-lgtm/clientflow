"""Domain errors for provider webhook ingress (CF-108).

Every message is deliberately generic. A failure must never echo the raw
payload, the supplied signature, the expected signature, the recipient or the
resolved tenant, so these strings are safe to return from the API and to log.
"""

from __future__ import annotations


class WebhookIngressError(Exception):
    """Base class carrying the stable HTTP status, code and detail."""

    status_code = 500
    code = "webhook_ingress_failed"
    detail = "The webhook could not be processed."

    def __init__(self) -> None:
        super().__init__(self.detail)


class WebhookUnauthorizedError(WebhookIngressError):
    """No usable provider configuration or a failed signature check."""

    status_code = 401
    code = "webhook_unauthorized"
    detail = "The webhook delivery could not be authenticated."


class MissingSignatureError(WebhookUnauthorizedError):
    """The signature or timestamp header is absent."""

    code = "webhook_signature_missing"


class InvalidSignatureError(WebhookUnauthorizedError):
    """The HMAC signature did not match."""

    code = "webhook_signature_invalid"


class StaleSignatureError(WebhookUnauthorizedError):
    """The timestamp is malformed or outside the replay window."""

    code = "webhook_signature_stale"


class WebhookPayloadError(WebhookIngressError):
    """The body is not a valid normalized provider event."""

    status_code = 422
    code = "webhook_payload_invalid"
    detail = "The webhook payload is invalid."


class WebhookConflictError(WebhookIngressError):
    """The same provider event id arrived with different content."""

    status_code = 409
    code = "webhook_event_conflict"
    detail = "The webhook event conflicts with an earlier delivery."


class WebhookStorageError(WebhookIngressError):
    """The event could not be committed; the delivery must be retried."""

    status_code = 503
    code = "webhook_storage_unavailable"
    detail = "The webhook could not be stored."


class WebhookConfigError(ValueError):
    """The server-side webhook configuration is ambiguous or unsafe.

    Raised at construction time, before any delivery is accepted, so a
    misconfigured process fails closed at startup rather than routing one
    provider's events into the wrong tenant's suppression list.
    """
