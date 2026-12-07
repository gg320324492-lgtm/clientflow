"""SparkPost-specific adapter boundary checks (CF-063).

The shared neutral contract lives in ``test_email_contract.py``. This file
checks the provider-specific surface: EU endpoint, idempotency header value,
payload translation, code 1600/1601 ordering, response mapping and the
fail-closed default transport.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

import pytest

from backend.integrations.email.dto import DeliveryState
from backend.integrations.email.errors import (
    EmailAuthError,
    EmailMappingError,
    EmailOperation,
    EmailOutcomeUnknownError,
    EmailPermanentError,
    EmailSendingDisabledError,
    EmailTransientError,
)
from backend.integrations.email.sparkpost import (
    EU_API_BASE_URL,
    SparkPostEmailAdapter,
    SparkPostTransport,
    SparkPostTransportError,
)
from backend.integrations.tests.test_email_contract import (
    FIXED_NOW,
    OPERATION_KEY,
    SYNTHETIC_API_KEY,
    FakeSparkPostTransport,
    Scenario,
    make_request,
)


class _StaticTransport:
    def __init__(self, response: Mapping[str, object]) -> None:
        self.response = response
        self.sends = 0

    async def send(
        self,
        *,
        api_key: str,
        url: str,
        idempotency_key: str,
        payload: Mapping[str, object],
    ) -> Mapping[str, object]:
        self.sends += 1
        return self.response

    async def get_delivery_status(
        self,
        *,
        api_key: str,
        url: str,
        provider_message_id: str,
    ) -> Mapping[str, object]:
        return self.response


class _RaisingTransport:
    def __init__(self, error: SparkPostTransportError) -> None:
        self.error = error

    async def send(
        self,
        *,
        api_key: str,
        url: str,
        idempotency_key: str,
        payload: Mapping[str, object],
    ) -> Mapping[str, object]:
        raise self.error

    async def get_delivery_status(
        self,
        *,
        api_key: str,
        url: str,
        provider_message_id: str,
    ) -> Mapping[str, object]:
        raise self.error


def _adapter(transport: SparkPostTransport) -> SparkPostEmailAdapter:
    return SparkPostEmailAdapter(
        api_key=SYNTHETIC_API_KEY,
        transport=transport,
        clock=lambda: FIXED_NOW,
    )


def test_eu_base_url_is_the_approved_region() -> None:
    assert EU_API_BASE_URL == "https://api.eu.sparkpost.com/api/v1"
    assert _adapter(FakeSparkPostTransport()).api_base_url == EU_API_BASE_URL


async def test_send_uses_eu_endpoint_and_idempotency_key() -> None:
    transport = FakeSparkPostTransport(scenario=Scenario.SUCCESS)
    adapter = _adapter(transport)

    await adapter.send_email(make_request())

    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert call.url == f"{EU_API_BASE_URL}/transmissions"
    assert call.idempotency_key == OPERATION_KEY
    assert call.api_key == SYNTHETIC_API_KEY


async def test_payload_maps_only_neutral_fields() -> None:
    transport = FakeSparkPostTransport(scenario=Scenario.SUCCESS)
    request = replace(
        make_request(),
        headers={"List-Unsubscribe": "<mailto:unsub@example.invalid>"},
    )
    adapter = _adapter(transport)

    await adapter.send_email(request)

    payload = transport.calls[0].payload
    content = payload["content"]
    assert isinstance(content, Mapping)
    sender = content["from"]
    assert isinstance(sender, Mapping)
    assert sender["email"] == "sender@example.invalid"
    assert content["subject"] == "Synthetic subject"
    assert content["text"] == "Synthetic body"
    assert content["html"] == "<p>Synthetic body</p>"
    assert content["headers"] == {"List-Unsubscribe": "<mailto:unsub@example.invalid>"}
    recipients = payload["recipients"]
    assert isinstance(recipients, list) and len(recipients) == 1
    first = recipients[0]
    assert isinstance(first, Mapping)
    address = first["address"]
    assert isinstance(address, Mapping)
    assert address["email"] == "recipient@example.invalid"
    assert payload["options"] == {"transactional": False}
    assert "sparkpost" not in repr(payload).casefold()


async def test_code_1600_wins_over_a_409_status() -> None:
    transport = _RaisingTransport(SparkPostTransportError(status_code=409, error_code="1600"))

    with pytest.raises(EmailPermanentError) as raised:
        await _adapter(transport).send_email(make_request())

    assert raised.value.retryable is False


async def test_code_1601_is_transient_even_with_the_same_status() -> None:
    transport = _RaisingTransport(
        SparkPostTransportError(status_code=409, error_code="1601", retry_after_seconds=12.0)
    )

    with pytest.raises(EmailTransientError) as raised:
        await _adapter(transport).send_email(make_request())

    assert raised.value.retryable is True
    assert raised.value.retry_after_seconds == 12.0


async def test_5xx_is_outcome_unknown_not_retryable() -> None:
    transport = _RaisingTransport(SparkPostTransportError(status_code=502))

    with pytest.raises(EmailOutcomeUnknownError) as raised:
        await _adapter(transport).send_email(make_request())

    assert raised.value.retryable is False


async def test_partial_rejection_without_acceptance_is_permanent() -> None:
    transport = _StaticTransport(
        {
            "results": {
                "id": "sp-message-synthetic-0002",
                "total_accepted_recipients": 0,
                "total_rejected_recipients": 1,
            }
        }
    )

    with pytest.raises(EmailPermanentError):
        await _adapter(transport).send_email(make_request())


async def test_unmappable_response_is_a_mapping_error() -> None:
    transport = _StaticTransport({"unexpected": "shape"})

    with pytest.raises(EmailMappingError) as raised:
        await _adapter(transport).send_email(make_request())

    assert raised.value.operation is EmailOperation.SEND_EMAIL


async def test_default_transport_refuses_real_sending() -> None:
    adapter = SparkPostEmailAdapter(api_key=SYNTHETIC_API_KEY, clock=lambda: FIXED_NOW)

    with pytest.raises(EmailSendingDisabledError) as raised:
        await adapter.send_email(make_request())

    assert raised.value.operation is EmailOperation.SEND_EMAIL
    assert raised.value.retryable is False

    with pytest.raises(EmailSendingDisabledError) as status_error:
        await adapter.get_delivery_status("sp-message-synthetic-0001")

    assert status_error.value.operation is EmailOperation.GET_DELIVERY_STATUS


def test_repr_never_contains_the_api_key() -> None:
    adapter = SparkPostEmailAdapter(api_key=SYNTHETIC_API_KEY)
    assert SYNTHETIC_API_KEY not in repr(adapter)
    assert "sparkpost" in repr(adapter)


async def test_message_events_bounce_maps_to_bounced() -> None:
    transport = FakeSparkPostTransport(scenario=Scenario.SUCCESS, status_state="bounce")

    status = await _adapter(transport).get_delivery_status("sp-message-synthetic-0001")

    assert status.state is DeliveryState.BOUNCED


async def test_status_transport_error_uses_the_status_operation() -> None:
    transport = _RaisingTransport(SparkPostTransportError(status_code=401))

    with pytest.raises(EmailAuthError) as raised:
        await _adapter(transport).get_delivery_status("sp-message-synthetic-0001")

    assert raised.value.operation is EmailOperation.GET_DELIVERY_STATUS
