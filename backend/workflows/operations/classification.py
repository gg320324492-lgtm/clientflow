"""Deterministic provider-error classification (CF-034).

The classification decides whether a failure is safe to retry. The critical
rule from ADR-005 and V0.2.1 §7 is that an ambiguous failure — especially a
timeout after bytes were sent — is **not** transient and **not** permanent: it
is ``UNKNOWN`` and must go through reconciliation. Treating a timeout as
retryable is the duplicate-write bug this ledger exists to prevent.

Callers classify with the provider-neutral helpers below. A provider adapter
may translate its own exception into one of these signals, but it must not
override the timeout rule.
"""

from __future__ import annotations

from backend.workflows.operations.models import OperationErrorClass

#: Provider-neutral failure signals understood by :func:`classify_signal`.
SIGNAL_TIMEOUT = "timeout"
SIGNAL_CONNECTION = "connection"
SIGNAL_RATE_LIMITED = "rate_limited"
SIGNAL_SERVER_ERROR = "server_error"
SIGNAL_REJECTED = "rejected"
SIGNAL_AMBIGUOUS = "ambiguous"


class ProviderTimeoutError(Exception):
    """The request timed out; the provider may or may not have committed."""


class ProviderConnectionError(Exception):
    """The connection failed before the request could be delivered."""


class ProviderRejectedError(Exception):
    """The provider definitively rejected the request (for example a 4xx)."""


def classify_signal(signal: str) -> OperationErrorClass:
    """Classify one provider-neutral failure signal.

    Unknown signals are deliberately ``UNKNOWN`` (conservative) so a new
    adapter cannot accidentally enable blind retries.
    """
    match signal:
        case "timeout" | "ambiguous":
            return OperationErrorClass.UNKNOWN
        case "connection" | "rate_limited" | "server_error":
            return OperationErrorClass.TRANSIENT
        case "rejected":
            return OperationErrorClass.PERMANENT
        case _:
            return OperationErrorClass.UNKNOWN


def classify_http_status(status_code: int) -> OperationErrorClass:
    """Classify a provider HTTP response status.

    * ``408`` is ambiguous (the provider may have written before timing out).
    * ``429`` and ``5xx`` are safe to retry.
    * Other ``4xx`` responses are permanent.
    * Anything else is ambiguous.
    """
    if status_code == 408:
        return OperationErrorClass.UNKNOWN
    if status_code == 429 or 500 <= status_code <= 599:
        return OperationErrorClass.TRANSIENT
    if 400 <= status_code <= 499:
        return OperationErrorClass.PERMANENT
    return OperationErrorClass.UNKNOWN


#: Stable, provider-neutral error-code prefixes understood by
#: :func:`classify_error_code`. Adapters translate their own codes into these
#: prefixes; an unrecognised code stays ``UNKNOWN`` so it cannot auto-retry.
_ERROR_CODE_CLASSES: tuple[tuple[tuple[str, ...], OperationErrorClass], ...] = (
    (
        (
            "timeout",
            "timed_out",
            "outcome_unknown",
            "ambiguous",
            "lost_response",
            "unknown",
        ),
        OperationErrorClass.UNKNOWN,
    ),
    (
        (
            "connection",
            "rate_limited",
            "rate_limit",
            "throttled",
            "server_error",
            "unavailable",
            "transient",
        ),
        OperationErrorClass.TRANSIENT,
    ),
    (
        (
            "invalid",
            "validation",
            "rejected",
            "unauthorized",
            "forbidden",
            "permission",
            "revoked",
            "policy",
            "unsupported",
            "permanent",
        ),
        OperationErrorClass.PERMANENT,
    ),
)


def classify_error_code(error_code: str | None) -> OperationErrorClass:
    """Classify a bounded runtime error code by its stable prefix.

    Matching is case-insensitive and prefix-based so ``rate_limited.429`` and
    ``server_error`` both map to ``TRANSIENT``. Unknown or missing codes are
    ``UNKNOWN``: the conservative default that forbids a blind retry.
    """
    if error_code is None:
        return OperationErrorClass.UNKNOWN
    normalized = error_code.strip().lower()
    if not normalized:
        return OperationErrorClass.UNKNOWN
    for prefixes, error_class in _ERROR_CODE_CLASSES:
        if any(normalized.startswith(prefix) for prefix in prefixes):
            return error_class
    return OperationErrorClass.UNKNOWN


def classify_exception(exc: BaseException) -> OperationErrorClass:
    """Classify a provider exception without importing a vendor SDK."""
    if isinstance(exc, ProviderTimeoutError):
        return OperationErrorClass.UNKNOWN
    if isinstance(exc, ProviderConnectionError):
        return OperationErrorClass.TRANSIENT
    if isinstance(exc, ProviderRejectedError):
        return OperationErrorClass.PERMANENT
    if isinstance(exc, TimeoutError):
        # Built-in/asyncio timeout: the write may have reached the provider.
        return OperationErrorClass.UNKNOWN
    if isinstance(exc, ConnectionError):
        return OperationErrorClass.TRANSIENT
    return OperationErrorClass.UNKNOWN
