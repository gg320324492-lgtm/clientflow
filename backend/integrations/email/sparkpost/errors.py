"""SparkPost transport errors and provider-to-neutral translation (CF-063).

Vendor error codes never leave this package. :func:`translate_transport_error`
turns a :class:`SparkPostTransportError` into the neutral taxonomy defined in
:mod:`backend.integrations.email.errors`.

SparkPost idempotency codes handled explicitly (DECISION-20261207-02 §7):

* ``1600`` — the same ``Idempotency-Key`` was already used with a different
  payload. Permanent; the caller must use a new logical operation (and should
  treat this as a programming error).
* ``1601`` — a send with the same key is still in flight. Transient; retry with
  the **same** key.

Timeouts and 5xx responses are mapped to ``outcome_unknown``: the provider may
already have accepted the message, so the caller reconciles before retrying.
"""

from __future__ import annotations

from backend.integrations.email.errors import (
    EmailAdapterError,
    EmailAuthError,
    EmailOperation,
    EmailOutcomeUnknownError,
    EmailPermanentError,
    EmailRateLimitError,
    EmailTransientError,
)

DUPLICATE_IDEMPOTENCY_KEY_CODE = "1600"
IDEMPOTENCY_KEY_IN_FLIGHT_CODE = "1601"


class SparkPostTransportError(Exception):
    """A provider failure that stays inside the SparkPost adapter package.

    It carries only routing metadata needed for classification — never the
    response body, credentials or the provider payload.
    """

    def __init__(
        self,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        retry_after_seconds: float | None = None,
        timed_out: bool = False,
        message: str = "SparkPost transport failure",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retry_after_seconds = retry_after_seconds
        self.timed_out = timed_out


def translate_transport_error(
    error: SparkPostTransportError,
    *,
    operation: EmailOperation,
) -> EmailAdapterError:
    """Map a SparkPost transport failure to one neutral adapter error."""
    code = (error.error_code or "").strip()

    if error.timed_out:
        return EmailOutcomeUnknownError(
            "Email provider did not confirm the send outcome; reconcile before retrying.",
            operation=operation,
        )

    if code == DUPLICATE_IDEMPOTENCY_KEY_CODE:
        return EmailPermanentError(
            "The idempotency key was already used with a different payload.",
            operation=operation,
        )
    if code == IDEMPOTENCY_KEY_IN_FLIGHT_CODE:
        return EmailTransientError(
            "A send with the same idempotency key is still in flight; retry with the same key.",
            operation=operation,
            retry_after_seconds=error.retry_after_seconds,
        )

    status = error.status_code
    if status in (401, 403):
        return EmailAuthError(
            "Email provider authentication failed.",
            operation=operation,
        )
    if status == 429:
        return EmailRateLimitError(
            "Email provider rate limit reached.",
            operation=operation,
            retry_after_seconds=error.retry_after_seconds,
        )
    if status is not None and 500 <= status <= 599:
        return EmailOutcomeUnknownError(
            "Email provider returned a server error without a confirmed outcome; "
            "reconcile before retrying.",
            operation=operation,
        )
    if status is not None and 400 <= status <= 499:
        return EmailPermanentError(
            "Email provider permanently rejected the message "
            "(invalid recipient or suppressed address).",
            operation=operation,
        )

    return EmailOutcomeUnknownError(
        "Email provider returned an unrecognized failure; reconcile before retrying.",
        operation=operation,
    )


__all__ = [
    "DUPLICATE_IDEMPOTENCY_KEY_CODE",
    "IDEMPOTENCY_KEY_IN_FLIGHT_CODE",
    "SparkPostTransportError",
    "translate_transport_error",
]
