"""SparkPost email adapter (CF-063).

Implements :class:`~backend.integrations.email.ports.EmailAdapterPort` for the
EU deployment approved in OD-03/OD-06. The provider-shaped payload never
escapes this package: the transport returns mappings and the adapter converts
them into neutral DTOs.

Real sending is off by default: constructing the adapter without an explicit
transport installs :class:`DisabledSparkPostTransport`, which refuses every
call. The API key is held privately and never appears in ``repr`` or errors.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import quote

from backend.integrations.email.dto import (
    EmailDeliveryStatus,
    EmailSendRequest,
    EmailSendResult,
)
from backend.integrations.email.errors import EmailOperation
from backend.integrations.email.sparkpost.errors import (
    SparkPostTransportError,
    translate_transport_error,
)
from backend.integrations.email.sparkpost.mapper import (
    build_transmission_payload,
    map_delivery_response,
    map_send_response,
)
from backend.integrations.email.sparkpost.transport import (
    DisabledSparkPostTransport,
    SparkPostTransport,
)

EU_API_BASE_URL = "https://api.eu.sparkpost.com/api/v1"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SparkPostEmailAdapter:
    """Email adapter for SparkPost's EU transmission API."""

    adapter_name = "sparkpost"

    def __init__(
        self,
        *,
        api_key: str,
        transport: SparkPostTransport | None = None,
        api_base_url: str = EU_API_BASE_URL,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not api_key.strip():
            msg = "SparkPost API key must be non-empty"
            raise ValueError(msg)
        self._api_key = api_key
        self._transport: SparkPostTransport = transport or DisabledSparkPostTransport()
        self.api_base_url = api_base_url.rstrip("/")
        self._clock = clock or _utc_now

    def __repr__(self) -> str:
        return f"SparkPostEmailAdapter(adapter_name={self.adapter_name!r})"

    async def send_email(self, request: EmailSendRequest) -> EmailSendResult:
        payload = build_transmission_payload(request)
        try:
            response = await self._transport.send(
                api_key=self._api_key,
                url=f"{self.api_base_url}/transmissions",
                idempotency_key=request.operation_key,
                payload=payload,
            )
        except SparkPostTransportError as error:
            raise translate_transport_error(error, operation=EmailOperation.SEND_EMAIL) from error
        return map_send_response(response, accepted_at=self._clock())

    async def get_delivery_status(self, provider_message_id: str) -> EmailDeliveryStatus:
        if not provider_message_id:
            msg = "provider_message_id must be non-empty"
            raise ValueError(msg)
        url = (
            f"{self.api_base_url}/message-events?message_ids={quote(provider_message_id, safe='')}"
        )
        try:
            response = await self._transport.get_delivery_status(
                api_key=self._api_key,
                url=url,
                provider_message_id=provider_message_id,
            )
        except SparkPostTransportError as error:
            raise translate_transport_error(
                error, operation=EmailOperation.GET_DELIVERY_STATUS
            ) from error
        return map_delivery_response(
            response,
            provider_message_id=provider_message_id,
            checked_at=self._clock(),
        )


__all__ = ["EU_API_BASE_URL", "SparkPostEmailAdapter"]
