"""Programmable in-memory email adapter for contract tests (CF-063).

This adapter implements the same
:class:`~backend.integrations.email.ports.EmailAdapterPort` as a real provider
adapter. Tests enqueue behaviours to simulate success and each neutral failure
category; nothing here performs network I/O or knows a provider payload.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from enum import StrEnum

from backend.integrations.email.dto import (
    DeliveryState,
    EmailDeliveryStatus,
    EmailSendRequest,
    EmailSendResult,
)
from backend.integrations.email.errors import (
    EmailAdapterError,
    EmailAuthError,
    EmailOperation,
    EmailOutcomeUnknownError,
    EmailPermanentError,
    EmailRateLimitError,
    EmailTransientError,
)


class FakeBehavior(StrEnum):
    """Programmable outcomes for one ``send_email`` call."""

    SUCCESS = "success"
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    PERMANENT = "permanent"
    TRANSIENT = "transient"
    OUTCOME_UNKNOWN = "outcome_unknown"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _error_for(behavior: FakeBehavior, retry_after_seconds: float) -> EmailAdapterError:
    if behavior is FakeBehavior.AUTH:
        return EmailAuthError(
            "Email provider authentication failed.",
            operation=EmailOperation.SEND_EMAIL,
        )
    if behavior is FakeBehavior.RATE_LIMIT:
        return EmailRateLimitError(
            "Email provider rate limit reached.",
            operation=EmailOperation.SEND_EMAIL,
            retry_after_seconds=retry_after_seconds,
        )
    if behavior is FakeBehavior.PERMANENT:
        return EmailPermanentError(
            "Email provider permanently rejected the message "
            "(invalid recipient or suppressed address).",
            operation=EmailOperation.SEND_EMAIL,
        )
    if behavior is FakeBehavior.TRANSIENT:
        return EmailTransientError(
            "A send with the same idempotency key is still in flight; retry with the same key.",
            operation=EmailOperation.SEND_EMAIL,
            retry_after_seconds=retry_after_seconds,
        )
    return EmailOutcomeUnknownError(
        "Email provider did not confirm the send outcome; reconcile before retrying.",
        operation=EmailOperation.SEND_EMAIL,
    )


class FakeEmailAdapter:
    """Deterministic adapter driven by a queue of behaviours."""

    adapter_name = "fake-email"

    def __init__(
        self,
        *,
        behaviors: Iterable[FakeBehavior] = (),
        delivery_state: DeliveryState = DeliveryState.ACCEPTED,
        retry_after_seconds: float = 30.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._behaviors: deque[FakeBehavior] = deque(behaviors)
        self.delivery_state = delivery_state
        self.retry_after_seconds = retry_after_seconds
        self._clock = clock or _utc_now
        self.sent_requests: list[EmailSendRequest] = []
        self.status_queries: list[str] = []
        self._sent_count = 0

    def enqueue(self, *behaviors: FakeBehavior) -> None:
        """Append behaviours; once exhausted every call succeeds."""
        self._behaviors.extend(behaviors)

    async def send_email(self, request: EmailSendRequest) -> EmailSendResult:
        self.sent_requests.append(request)
        behavior = self._behaviors.popleft() if self._behaviors else FakeBehavior.SUCCESS
        if behavior is not FakeBehavior.SUCCESS:
            raise _error_for(behavior, self.retry_after_seconds)
        self._sent_count += 1
        return EmailSendResult(
            provider_message_id=f"fake-email-{self._sent_count:04d}",
            state=DeliveryState.ACCEPTED,
            accepted_at=self._clock(),
        )

    async def get_delivery_status(self, provider_message_id: str) -> EmailDeliveryStatus:
        if not provider_message_id:
            msg = "provider_message_id must be non-empty"
            raise ValueError(msg)
        self.status_queries.append(provider_message_id)
        return EmailDeliveryStatus(
            provider_message_id=provider_message_id,
            state=self.delivery_state,
            checked_at=self._clock(),
        )


__all__ = ["FakeBehavior", "FakeEmailAdapter"]
