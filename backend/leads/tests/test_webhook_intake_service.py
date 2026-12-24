"""Unit tests for webhook authentication, replay and schema validation (CF-021)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from backend.leads.intake.errors import (
    EndpointUnavailableError,
    ExpiredTimestampError,
    InvalidCredentialsError,
    InvalidIdempotencyKeyError,
    InvalidPayloadError,
    InvalidSignatureError,
    MissingCredentialsError,
    MissingIdempotencyKeyError,
    RateLimitedError,
    ReplayedRequestError,
)
from backend.leads.intake.idempotency import MAX_EVENT_IDENTITY_LENGTH
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookIdempotencyMode,
)
from backend.leads.intake.rate_limit import FixedWindowRateLimiter
from backend.leads.intake.replay import ReplayGuard
from backend.leads.intake.secrets import EnvironmentSigningSecretResolver
from backend.leads.intake.service import WebhookIntakeService
from backend.shared.security.webhooks import hash_bearer_token, sign_hmac_sha256

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
BODY = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Alex Morgan"}}'
SECRET_REF = "CLIENTFLOW_TEST_WEBHOOK_SECRET"
SECRET = "synthetic-signing-secret"
BEARER_TOKEN = "cf_wh_synthetic_token"


def _endpoint(
    *,
    auth_mode: WebhookAuthMode,
    idempotency_mode: WebhookIdempotencyMode = WebhookIdempotencyMode.HEADER,
    token_hash: str | None = None,
    signing_secret_ref: str | None = None,
    source_event_id_path: str | None = None,
) -> WebhookEndpoint:
    return WebhookEndpoint(
        id=uuid4(),
        tenant_id=uuid4(),
        source="website_form",
        endpoint_key=f"wh_{uuid4().hex}",
        auth_mode=auth_mode,
        token_hash=token_hash,
        signing_secret_ref=signing_secret_ref,
        idempotency_mode=idempotency_mode,
        source_event_id_path=source_event_id_path,
        status="active",
    )


def _service(
    *,
    rate_limit: int | None = None,
    secrets: dict[str, str] | None = None,
) -> WebhookIntakeService:
    return WebhookIntakeService(
        signing_secrets=EnvironmentSigningSecretResolver(secrets or {}),
        replay_guard=ReplayGuard(ttl_seconds=600),
        rate_limiter=(
            FixedWindowRateLimiter(limit=rate_limit, window_seconds=60)
            if rate_limit is not None
            else None
        ),
        timestamp_tolerance=timedelta(seconds=300),
        clock=lambda: NOW,
    )


def _signed_headers(*, timestamp: datetime = NOW) -> dict[str, str]:
    return {
        "x-clientflow-signature": f"sha256={sign_hmac_sha256(SECRET, BODY)}",
        "x-clientflow-timestamp": timestamp.isoformat(),
    }


def _bearer_endpoint() -> WebhookEndpoint:
    return _endpoint(
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
    )


def _hmac_endpoint(
    *,
    signing_secret_ref: str | None = SECRET_REF,
    idempotency_mode: WebhookIdempotencyMode = WebhookIdempotencyMode.HEADER,
) -> WebhookEndpoint:
    return _endpoint(
        auth_mode=WebhookAuthMode.HMAC_SHA256,
        signing_secret_ref=signing_secret_ref,
        idempotency_mode=idempotency_mode,
    )


def test_bearer_endpoint_accepts_matching_token() -> None:
    service = _service()
    service.authenticate(
        _bearer_endpoint(),
        raw_body=BODY,
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
    )


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"authorization": "Bearer wrong-token"},
        {"authorization": "Basic dXNlcjpwYXNz"},
        {"authorization": "Bearer "},
    ],
)
def test_bearer_endpoint_rejects_missing_or_wrong_token(headers: dict[str, str]) -> None:
    service = _service()

    with pytest.raises((MissingCredentialsError, InvalidCredentialsError)):
        service.authenticate(_bearer_endpoint(), raw_body=BODY, headers=headers)


def test_bearer_endpoint_without_stored_digest_is_unavailable() -> None:
    service = _service()
    endpoint = _endpoint(auth_mode=WebhookAuthMode.BEARER_TOKEN)

    with pytest.raises(EndpointUnavailableError):
        service.authenticate(
            endpoint,
            raw_body=BODY,
            headers={"authorization": f"Bearer {BEARER_TOKEN}"},
        )


def test_hmac_endpoint_accepts_valid_signature() -> None:
    service = _service(secrets={SECRET_REF: SECRET})

    service.authenticate(_hmac_endpoint(), raw_body=BODY, headers=_signed_headers())


def test_hmac_endpoint_rejects_missing_headers() -> None:
    service = _service(secrets={SECRET_REF: SECRET})

    with pytest.raises(MissingCredentialsError):
        service.authenticate(_hmac_endpoint(), raw_body=BODY, headers={})


def test_hmac_endpoint_rejects_invalid_signature() -> None:
    service = _service(secrets={SECRET_REF: SECRET})
    headers = _signed_headers()
    headers["x-clientflow-signature"] = "sha256=deadbeef"

    with pytest.raises(InvalidSignatureError):
        service.authenticate(_hmac_endpoint(), raw_body=BODY, headers=headers)


def test_hmac_endpoint_rejects_stale_and_future_timestamps() -> None:
    service = _service(secrets={SECRET_REF: SECRET})

    with pytest.raises(ExpiredTimestampError):
        service.authenticate(
            _hmac_endpoint(),
            raw_body=BODY,
            headers=_signed_headers(timestamp=NOW - timedelta(seconds=301)),
        )
    with pytest.raises(ExpiredTimestampError):
        service.authenticate(
            _hmac_endpoint(),
            raw_body=BODY,
            headers=_signed_headers(timestamp=NOW + timedelta(seconds=301)),
        )


def test_hmac_endpoint_rejects_replayed_delivery() -> None:
    service = _service(secrets={SECRET_REF: SECRET})
    endpoint = _hmac_endpoint()
    headers = _signed_headers()

    service.authenticate(endpoint, raw_body=BODY, headers=headers)
    with pytest.raises(ReplayedRequestError):
        service.authenticate(endpoint, raw_body=BODY, headers=headers)


def test_hmac_endpoint_without_resolvable_secret_is_unavailable() -> None:
    service = _service(secrets={})

    with pytest.raises(EndpointUnavailableError):
        service.authenticate(_hmac_endpoint(), raw_body=BODY, headers=_signed_headers())


def test_invalid_signature_does_not_poison_replay_cache() -> None:
    service = _service(secrets={SECRET_REF: SECRET})
    endpoint = _hmac_endpoint()
    headers = _signed_headers()
    rejected = dict(headers, **{"x-clientflow-signature": "sha256=deadbeef"})

    with pytest.raises(InvalidSignatureError):
        service.authenticate(endpoint, raw_body=BODY, headers=rejected)
    service.authenticate(endpoint, raw_body=BODY, headers=headers)


async def test_rate_limit_rejects_excess_deliveries() -> None:
    service = _service(rate_limit=1)
    endpoint = _bearer_endpoint()

    await service.enforce_rate_limit(endpoint)
    with pytest.raises(RateLimitedError):
        await service.enforce_rate_limit(endpoint)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not-json",
        b"[]",
        b'{"event_id":"evt-1"}',
        b'{"lead":{}}',
        b'{"lead":{"name":"Alex"},"unexpected":true}',
        b'{"lead":{"name":"Alex\\u0000"}}',
    ],
)
def test_parse_payload_rejects_invalid_schema(body: bytes) -> None:
    service = _service()

    with pytest.raises(InvalidPayloadError):
        service.parse_payload(body)


def test_parse_payload_accepts_minimal_envelope() -> None:
    service = _service()
    event = service.parse_payload(BODY)

    assert event.event_id == "evt-1"
    assert event.lead.name == "Alex Morgan"


def test_source_identity_uses_configured_mode() -> None:
    service = _service()
    event = service.parse_payload(
        b'{"metadata":{"form_id":"contact-us"},"lead":{"name":"Alex Morgan"}}'
    )

    header_endpoint = _endpoint(
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        idempotency_mode=WebhookIdempotencyMode.HEADER,
    )
    assert (
        service.source_event_identity(
            header_endpoint,
            event,
            headers={"idempotency-key": "source-123"},
        )
        == "source-123"
    )
    assert service.source_event_identity(header_endpoint, event, headers={}) is None

    payload_endpoint = _endpoint(
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path="metadata.form_id",
    )
    assert service.source_event_identity(payload_endpoint, event, headers={}) == "contact-us"


def test_required_source_identity_rejects_missing_header() -> None:
    service = _service()
    event = service.parse_payload(BODY)
    endpoint = _endpoint(auth_mode=WebhookAuthMode.BEARER_TOKEN)

    with pytest.raises(MissingIdempotencyKeyError):
        service.require_source_event_identity(endpoint, event, headers={})

    with pytest.raises(MissingIdempotencyKeyError):
        service.require_source_event_identity(
            endpoint,
            event,
            headers={"idempotency-key": "   "},
        )


def test_required_source_identity_enforces_the_storage_bound() -> None:
    service = _service()
    event = service.parse_payload(BODY)
    endpoint = _endpoint(auth_mode=WebhookAuthMode.BEARER_TOKEN)

    with pytest.raises(InvalidIdempotencyKeyError):
        service.require_source_event_identity(
            endpoint,
            event,
            headers={"idempotency-key": "x" * (MAX_EVENT_IDENTITY_LENGTH + 1)},
        )


def test_required_source_identity_rejects_empty_payload_field() -> None:
    service = _service()
    event = service.parse_payload(b'{"metadata":{"form_id":""},"lead":{"name":"Alex Morgan"}}')
    endpoint = _endpoint(
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path="metadata.form_id",
    )

    with pytest.raises(MissingIdempotencyKeyError):
        service.require_source_event_identity(endpoint, event, headers={})
