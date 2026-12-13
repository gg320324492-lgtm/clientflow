"""Pure tests for provider webhook signature and envelope validation (CF-108).

No network and no database: fake secrets, fake payloads and an injected clock.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from backend.communication.models import (
    SuppressionReason,
    WebhookDeliveryState,
    WebhookEventType,
)
from backend.communication.webhooks import (
    InvalidSignatureError,
    MissingSignatureError,
    ProviderWebhookConfig,
    RejectingWebhookConfigResolver,
    StaleSignatureError,
    StaticWebhookConfigResolver,
    WebhookPayloadError,
    WebhookUnauthorizedError,
    idempotency_fingerprint,
    parse_event,
    payload_digest,
    sign_webhook_request,
    suppression_reason_for,
    verify_webhook_signature,
)
from backend.communication.webhooks.signature import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    resolve_provider_config,
)
from backend.integrations.email.dto import DeliveryState

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
SECRET = "synthetic-webhook-secret-0001"
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TIMESTAMP = str(int(NOW.timestamp()))
BODY = json.dumps(
    {
        "event_id": "evt-0001",
        "event_type": "unsubscribe",
        "recipient": "Person@Example.test",
    }
).encode()


def _config(secret: str = SECRET, *, provider: str = "sparkpost") -> ProviderWebhookConfig:
    return ProviderWebhookConfig(provider=provider, tenant_id=TENANT_ID, secret=secret)


def _headers(
    body: bytes = BODY, *, secret: str = SECRET, timestamp: str = TIMESTAMP
) -> dict[str, str]:
    return {
        TIMESTAMP_HEADER: timestamp,
        SIGNATURE_HEADER: sign_webhook_request(secret=secret, timestamp=timestamp, raw_body=body),
    }


def test_valid_signature_passes() -> None:
    verify_webhook_signature(config=_config(), headers=_headers(), raw_body=BODY, now=NOW)


def test_header_lookup_is_case_insensitive() -> None:
    headers = {key.upper(): value for key, value in _headers().items()}

    verify_webhook_signature(config=_config(), headers=headers, raw_body=BODY, now=NOW)


def test_tampered_body_is_rejected() -> None:
    with pytest.raises(InvalidSignatureError):
        verify_webhook_signature(
            config=_config(),
            headers=_headers(),
            raw_body=BODY + b" ",
            now=NOW,
        )


def test_wrong_secret_is_rejected() -> None:
    with pytest.raises(InvalidSignatureError):
        verify_webhook_signature(
            config=_config("different-secret"),
            headers=_headers(),
            raw_body=BODY,
            now=NOW,
        )


def test_missing_signature_header_is_rejected() -> None:
    headers = _headers()
    del headers[SIGNATURE_HEADER]

    with pytest.raises(MissingSignatureError):
        verify_webhook_signature(config=_config(), headers=headers, raw_body=BODY, now=NOW)


def test_missing_timestamp_header_is_rejected() -> None:
    headers = _headers()
    del headers[TIMESTAMP_HEADER]

    with pytest.raises(MissingSignatureError):
        verify_webhook_signature(config=_config(), headers=headers, raw_body=BODY, now=NOW)


def test_stale_timestamp_is_rejected_even_with_valid_signature() -> None:
    stale = str(int((NOW - timedelta(minutes=6)).timestamp()))

    with pytest.raises(StaleSignatureError):
        verify_webhook_signature(
            config=_config(),
            headers=_headers(timestamp=stale),
            raw_body=BODY,
            now=NOW,
        )


def test_future_timestamp_outside_window_is_rejected() -> None:
    future = str(int((NOW + timedelta(minutes=6)).timestamp()))

    with pytest.raises(StaleSignatureError):
        verify_webhook_signature(
            config=_config(),
            headers=_headers(timestamp=future),
            raw_body=BODY,
            now=NOW,
        )


def test_timestamp_within_window_is_accepted() -> None:
    earlier = str(int((NOW - timedelta(minutes=4)).timestamp()))

    verify_webhook_signature(
        config=_config(),
        headers=_headers(timestamp=earlier),
        raw_body=BODY,
        now=NOW,
    )


def test_malformed_timestamp_is_rejected() -> None:
    with pytest.raises(StaleSignatureError):
        verify_webhook_signature(
            config=_config(),
            headers={TIMESTAMP_HEADER: "not-a-timestamp", SIGNATURE_HEADER: "sha256=00"},
            raw_body=BODY,
            now=NOW,
        )


def test_secret_is_hidden_from_repr() -> None:
    assert SECRET not in repr(_config())


def test_rejecting_resolver_denies_every_provider() -> None:
    with pytest.raises(WebhookUnauthorizedError):
        resolve_provider_config(RejectingWebhookConfigResolver(), "sparkpost")


def test_unknown_or_malformed_provider_is_denied() -> None:
    resolver = StaticWebhookConfigResolver({"sparkpost": _config()})

    with pytest.raises(WebhookUnauthorizedError):
        resolve_provider_config(resolver, "mailgun")
    with pytest.raises(WebhookUnauthorizedError):
        resolve_provider_config(resolver, "../../secret")


def test_config_provider_must_match_requested_provider() -> None:
    resolver = StaticWebhookConfigResolver({"sparkpost": _config(provider="mailgun")})

    with pytest.raises(WebhookUnauthorizedError):
        resolve_provider_config(resolver, "sparkpost")


def test_delivery_state_mirrors_cf063() -> None:
    assert {state.value for state in WebhookDeliveryState} == {
        state.value for state in DeliveryState
    }


def test_envelope_normalizes_recipient_and_derives_state() -> None:
    envelope = parse_event(BODY)

    assert envelope.event_id == "evt-0001"
    assert envelope.event_type is WebhookEventType.UNSUBSCRIBE
    assert envelope.recipient == "person@example.test"
    assert envelope.delivery_state is WebhookDeliveryState.UNKNOWN


def test_delivery_envelope_needs_no_recipient() -> None:
    envelope = parse_event(b'{"event_id": "evt-2", "event_type": "delivery"}')

    assert envelope.recipient is None
    assert envelope.delivery_state is WebhookDeliveryState.DELIVERED


@pytest.mark.parametrize("event_type", ["bounce", "complaint", "unsubscribe"])
def test_suppression_events_require_a_recipient(event_type: str) -> None:
    body = json.dumps({"event_id": "evt-3", "event_type": event_type}).encode()

    with pytest.raises(WebhookPayloadError):
        parse_event(body)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not-json",
        b"[]",
        b'{"event_id": "", "event_type": "delivery"}',
        b'{"event_id": "e", "event_type": "opened"}',
        b'{"event_id": "e", "event_type": "delivery", "extra": true}',
        b'{"event_id": "e\\u0001", "event_type": "delivery"}',
    ],
)
def test_invalid_payloads_are_rejected_without_echo(body: bytes) -> None:
    with pytest.raises(WebhookPayloadError) as error:
        parse_event(body)

    if body:
        assert body.decode("utf-8", errors="ignore") not in str(error.value)


def test_suppression_mapping_is_explicit() -> None:
    assert suppression_reason_for(WebhookEventType.DELIVERY) is None
    assert suppression_reason_for(WebhookEventType.BOUNCE) is SuppressionReason.HARD_BOUNCED
    assert suppression_reason_for(WebhookEventType.COMPLAINT) is SuppressionReason.COMPLAINED
    assert suppression_reason_for(WebhookEventType.UNSUBSCRIBE) is SuppressionReason.UNSUBSCRIBED


def test_fingerprint_ignores_event_id_and_changes_with_content() -> None:
    first = parse_event(BODY)
    same_content = parse_event(
        b'{"event_id": "evt-other", "event_type": "unsubscribe", "recipient": "person@example.test"}'
    )
    different_recipient = parse_event(
        b'{"event_id": "evt-0001", "event_type": "unsubscribe", "recipient": "other@example.test"}'
    )

    assert idempotency_fingerprint(provider="sparkpost", envelope=first) == idempotency_fingerprint(
        provider="sparkpost", envelope=same_content
    )
    assert idempotency_fingerprint(provider="sparkpost", envelope=first) != idempotency_fingerprint(
        provider="sparkpost", envelope=different_recipient
    )
    assert "person@example.test" not in idempotency_fingerprint(
        provider="sparkpost", envelope=first
    )


def test_payload_digest_is_stable() -> None:
    assert payload_digest(BODY) == payload_digest(BODY)
    assert payload_digest(BODY) != payload_digest(BODY + b" ")


def test_previous_secret_is_accepted_during_rotation() -> None:
    config = ProviderWebhookConfig(
        provider="sparkpost",
        tenant_id=TENANT_ID,
        secret="new-secret-0002",
        previous_secret=SECRET,
    )

    verify_webhook_signature(
        config=config,
        headers=_headers(secret=SECRET),
        raw_body=BODY,
        now=NOW,
    )


def test_unrelated_secret_is_still_rejected_when_previous_is_configured() -> None:
    config = ProviderWebhookConfig(
        provider="sparkpost",
        tenant_id=TENANT_ID,
        secret="new-secret-0002",
        previous_secret=SECRET,
    )

    with pytest.raises(InvalidSignatureError):
        verify_webhook_signature(
            config=config,
            headers=_headers(secret="attacker-secret"),
            raw_body=BODY,
            now=NOW,
        )


def test_unsupported_provider_is_rejected_before_signature_check() -> None:
    resolver = StaticWebhookConfigResolver(
        {"sendgrid": ProviderWebhookConfig(provider="sendgrid", tenant_id=TENANT_ID, secret=SECRET)}
    )

    with pytest.raises(WebhookUnauthorizedError):
        resolve_provider_config(resolver, "sendgrid")
