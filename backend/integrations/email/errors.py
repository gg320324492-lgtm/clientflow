"""Provider-neutral email adapter error taxonomy (CF-063).

Adapters translate vendor-specific failures into these categories at their own
boundary. Callers may branch on ``category`` and ``retryable`` but never
receive a vendor error code, raw response body or provider object.

Send safety mirrors the CRM adapter contract: :class:`EmailOutcomeUnknownError`
is deliberately **not** retryable. A timeout or an unreadable 5xx means the
provider may already have accepted the message; the caller must reconcile
(typically by replaying the same ``operation_key``) before attempting another
send.
"""

from __future__ import annotations

from enum import StrEnum


class EmailErrorCategory(StrEnum):
    """Stable, provider-neutral failure categories."""

    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    PERMANENT = "permanent"
    TRANSIENT = "transient"
    OUTCOME_UNKNOWN = "outcome_unknown"
    MAPPING_INVALID = "mapping_invalid"


class EmailOperation(StrEnum):
    """The adapter call associated with a result or error."""

    SEND_EMAIL = "send_email"
    GET_DELIVERY_STATUS = "get_delivery_status"


class EmailAdapterError(Exception):
    """Base error surfaced by every email adapter.

    ``message`` is safe to log and show to operators. It must not contain
    credentials, provider payloads or vendor-specific error bodies.
    """

    category: EmailErrorCategory = EmailErrorCategory.PERMANENT
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        operation: EmailOperation | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.operation = operation
        self.retry_after_seconds = retry_after_seconds

    def as_details(self) -> dict[str, object]:
        """Return a small, JSON-safe description for API and log boundaries."""
        details: dict[str, object] = {
            "category": self.category.value,
            "retryable": self.retryable,
            "message": self.message,
        }
        if self.operation is not None:
            details["operation"] = self.operation.value
        if self.retry_after_seconds is not None:
            details["retry_after_seconds"] = self.retry_after_seconds
        return details


class EmailAuthError(EmailAdapterError):
    """Credentials are missing, expired or lack the required scope."""

    category = EmailErrorCategory.AUTH


class EmailRateLimitError(EmailAdapterError):
    """The provider asked us to slow down; honour ``retry_after_seconds``."""

    category = EmailErrorCategory.RATE_LIMIT
    retryable = True


class EmailPermanentError(EmailAdapterError):
    """The message can never be accepted as sent (invalid recipient, suppressed)."""

    category = EmailErrorCategory.PERMANENT


class EmailTransientError(EmailAdapterError):
    """A retry with the same operation key may succeed."""

    category = EmailErrorCategory.TRANSIENT
    retryable = True


class EmailOutcomeUnknownError(EmailAdapterError):
    """The send may or may not have been accepted; never retry blindly."""

    category = EmailErrorCategory.OUTCOME_UNKNOWN
    retryable = False


class EmailMappingError(EmailAdapterError):
    """A provider response could not be mapped to the neutral contract."""

    category = EmailErrorCategory.MAPPING_INVALID


class EmailSendingDisabledError(EmailPermanentError):
    """Real sending is disabled until the activation gates in §9 are met."""


__all__ = [
    "EmailAdapterError",
    "EmailAuthError",
    "EmailErrorCategory",
    "EmailMappingError",
    "EmailOperation",
    "EmailOutcomeUnknownError",
    "EmailPermanentError",
    "EmailRateLimitError",
    "EmailSendingDisabledError",
    "EmailTransientError",
]
