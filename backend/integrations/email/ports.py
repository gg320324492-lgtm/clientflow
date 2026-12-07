"""Provider-neutral email adapter port (CF-063).

Application code depends on :class:`EmailAdapterPort` only. Provider adapters
own SDKs, credentials, retry quirks and payload translation. Nothing in this
module imports a vendor package, an HTTP client or the fake adapter.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from backend.integrations.email.dto import (
    EmailDeliveryStatus,
    EmailSendRequest,
    EmailSendResult,
)


@runtime_checkable
class EmailAdapterPort(Protocol):
    """Replaceable email sending boundary (DECISION-20261207-02 §7)."""

    @property
    def adapter_name(self) -> str:
        """Stable logical adapter name for diagnostics; never a payload field."""
        ...

    async def send_email(self, request: EmailSendRequest) -> EmailSendResult:
        """Send one message, passing ``request.operation_key`` to the provider.

        Retries of the same logical send reuse the same operation key. An
        unconfirmed outcome raises
        :class:`~backend.integrations.email.errors.EmailOutcomeUnknownError`;
        callers must reconcile before retrying.
        """
        ...

    async def get_delivery_status(self, provider_message_id: str) -> EmailDeliveryStatus:
        """Return the last known delivery state for an accepted message."""
        ...


__all__ = ["EmailAdapterPort"]
