"""Provider-neutral CRM adapter error taxonomy (CF-030).

Adapters translate vendor-specific failures into these categories at their own
boundary. Callers may branch on ``category`` and ``retryable`` but must never
receive a vendor error code, raw response body or provider object.

Write safety: ``CrmOutcomeUnknownError`` is deliberately not retryable. An
unknown outcome means the write may already have been applied; retrying it
blindly could duplicate an external record. The caller must reconcile through
the operation ledger before attempting the write again.
"""

from __future__ import annotations

from enum import StrEnum

from backend.integrations.contracts.operations import CrmOperation


class CrmErrorCategory(StrEnum):
    """Stable, provider-neutral failure categories."""

    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    NOT_FOUND = "not_found"
    MAPPING_INVALID = "mapping_invalid"
    AMBIGUOUS_MATCH = "ambiguous_match"
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    OUTCOME_UNKNOWN = "outcome_unknown"


class CrmAdapterError(Exception):
    """Base error surfaced by every CRM adapter.

    ``message`` is safe to log and show to operators. It must not contain
    credentials, provider payloads or vendor-specific error bodies.
    """

    category: CrmErrorCategory = CrmErrorCategory.PERMANENT
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        operation: CrmOperation | None = None,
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

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(category={self.category.value!r}, "
            f"retryable={self.retryable!r}, message={self.message!r})"
        )


class CrmAuthError(CrmAdapterError):
    """Credentials or granted scopes are missing, expired or rejected."""

    category = CrmErrorCategory.AUTH
    retryable = False


class CrmRateLimitError(CrmAdapterError):
    """The provider throttled the call; retry only after the stated delay."""

    category = CrmErrorCategory.RATE_LIMIT
    retryable = True


class CrmNotFoundError(CrmAdapterError):
    """The requested external record does not exist."""

    category = CrmErrorCategory.NOT_FOUND
    retryable = False


class CrmMappingError(CrmAdapterError):
    """A canonical field or mapping cannot be expressed by the provider."""

    category = CrmErrorCategory.MAPPING_INVALID
    retryable = False


class CrmAmbiguousMatchError(CrmMappingError):
    """Several external contacts matched; a human must choose.

    Returning an arbitrary match would silently merge distinct records, so the
    contract requires the caller to create a review task instead.
    """

    category = CrmErrorCategory.AMBIGUOUS_MATCH


class CrmTransientError(CrmAdapterError):
    """A temporary failure (timeout, unavailable dependency) worth retrying."""

    category = CrmErrorCategory.TRANSIENT
    retryable = True


class CrmPermanentError(CrmAdapterError):
    """A failure that will not succeed on retry without a configuration change."""

    category = CrmErrorCategory.PERMANENT
    retryable = False


class CrmOutcomeUnknownError(CrmAdapterError):
    """A write whose external effect could not be confirmed.

    Never retried automatically: the record may already exist externally.
    Resolve through reconciliation first.
    """

    category = CrmErrorCategory.OUTCOME_UNKNOWN
    retryable = False
