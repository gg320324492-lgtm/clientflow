"""Provider webhook ingress and unsubscribe primitives (CF-108)."""

from backend.communication.webhooks.errors import (
    InvalidSignatureError,
    MissingSignatureError,
    StaleSignatureError,
    WebhookConflictError,
    WebhookIngressError,
    WebhookPayloadError,
    WebhookStorageError,
    WebhookUnauthorizedError,
)
from backend.communication.webhooks.events import (
    WebhookEventEnvelope,
    idempotency_fingerprint,
    parse_event,
    payload_digest,
    suppression_reason_for,
)
from backend.communication.webhooks.service import (
    EmailWebhookService,
    WebhookIngestOutcome,
    WebhookIngestResult,
)
from backend.communication.webhooks.signature import (
    DEFAULT_TIMESTAMP_TOLERANCE,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    ProviderWebhookConfig,
    ProviderWebhookConfigResolver,
    RejectingWebhookConfigResolver,
    StaticWebhookConfigResolver,
    sign_webhook_request,
    verify_webhook_signature,
)

__all__ = [
    "DEFAULT_TIMESTAMP_TOLERANCE",
    "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER",
    "EmailWebhookService",
    "InvalidSignatureError",
    "MissingSignatureError",
    "ProviderWebhookConfig",
    "ProviderWebhookConfigResolver",
    "RejectingWebhookConfigResolver",
    "StaleSignatureError",
    "StaticWebhookConfigResolver",
    "WebhookConflictError",
    "WebhookEventEnvelope",
    "WebhookIngestOutcome",
    "WebhookIngestResult",
    "WebhookIngressError",
    "WebhookPayloadError",
    "WebhookStorageError",
    "WebhookUnauthorizedError",
    "idempotency_fingerprint",
    "parse_event",
    "payload_digest",
    "sign_webhook_request",
    "suppression_reason_for",
    "verify_webhook_signature",
]
