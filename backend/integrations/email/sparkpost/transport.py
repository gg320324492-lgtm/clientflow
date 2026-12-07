"""SparkPost transport seam and the fail-closed default (CF-063).

The transport owns HTTP, credentials and provider payload shapes. The default
:class:`DisabledSparkPostTransport` refuses every outbound call, mirroring
``DisabledHighLevelReadClient``: no code path can send real email until a real
transport is injected after the §9 activation gates are met.

A real transport (CF-1xx) must use the EU base URL
``https://api.eu.sparkpost.com/api/v1``, set the ``Idempotency-Key`` header and
raise :class:`SparkPostTransportError` on failure. Test transports record the
arguments and return synthetic mappings.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from backend.integrations.email.errors import (
    EmailOperation,
    EmailSendingDisabledError,
)

SENDING_DISABLED_REASON = (
    "Real email sending is disabled until the activation gates in DECISION-20261207-02 §9 are met."
)


class SparkPostTransport(Protocol):
    """Live HTTP transport. Only tests may implement it in CF-063."""

    async def send(
        self,
        *,
        api_key: str,
        url: str,
        idempotency_key: str,
        payload: Mapping[str, object],
    ) -> Mapping[str, object]:
        """POST one transmission; return the decoded provider response."""
        ...

    async def get_delivery_status(
        self,
        *,
        api_key: str,
        url: str,
        provider_message_id: str,
    ) -> Mapping[str, object]:
        """Query provider events; return one decoded response mapping."""
        ...


class DisabledSparkPostTransport:
    """Default transport: rejects every call and performs no network I/O."""

    async def send(
        self,
        *,
        api_key: str,
        url: str,
        idempotency_key: str,
        payload: Mapping[str, object],
    ) -> Mapping[str, object]:
        raise EmailSendingDisabledError(
            SENDING_DISABLED_REASON,
            operation=EmailOperation.SEND_EMAIL,
        )

    async def get_delivery_status(
        self,
        *,
        api_key: str,
        url: str,
        provider_message_id: str,
    ) -> Mapping[str, object]:
        raise EmailSendingDisabledError(
            SENDING_DISABLED_REASON,
            operation=EmailOperation.GET_DELIVERY_STATUS,
        )


__all__ = [
    "DisabledSparkPostTransport",
    "SENDING_DISABLED_REASON",
    "SparkPostTransport",
]
