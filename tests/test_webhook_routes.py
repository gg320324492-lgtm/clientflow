"""End-to-end ingress tests for the inbound webhook router (CF-021)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.leads.intake.errors import (
    EventPersistenceError,
    IdempotencyKeyConflictError,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookIdempotencyMode,
)
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    RecordedSourceEvent,
)
from backend.shared.security.webhooks import hash_bearer_token, sign_hmac_sha256

TEST_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test"
)
SECRET_REF = "CLIENTFLOW_ROUTE_TEST_WEBHOOK_SECRET"
SECRET = "route-test-signing-secret"
BEARER_TOKEN = "cf_wh_route_test_token"
BODY = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Alex Morgan"}}'


class StubReadinessProbe:
    """Readiness probe that never touches a database."""

    async def check(self) -> None:
        return None


class FakeEndpointRepository:
    """In-memory endpoint lookup for route tests."""

    def __init__(self, endpoints: list[WebhookEndpoint]) -> None:
        self._endpoints = {endpoint.endpoint_key: endpoint for endpoint in endpoints}

    async def find_active(self, endpoint_key: str) -> WebhookEndpoint | None:
        return self._endpoints.get(endpoint_key)


class FakeSourceEventWriter:
    """In-memory durable writer recording what the route committed."""

    def __init__(
        self,
        *,
        fail: bool = False,
        duplicate: bool = False,
        conflict: bool = False,
    ) -> None:
        self.records: list[AcceptedSourceEvent] = []
        self.calls = 0
        self.fail = fail
        self.duplicate = duplicate
        self.conflict = conflict

    async def record_accepted(self, accepted: AcceptedSourceEvent) -> RecordedSourceEvent:
        self.calls += 1
        if self.fail:
            raise EventPersistenceError()
        if self.conflict:
            raise IdempotencyKeyConflictError()
        self.records.append(accepted)
        return RecordedSourceEvent(
            event_id=uuid4(),
            outbox_id=None if self.duplicate else uuid4(),
            duplicate=self.duplicate,
            source_event_id=accepted.idempotency_key,
        )


def _endpoint(
    *,
    endpoint_key: str,
    auth_mode: WebhookAuthMode,
    token_hash: str | None = None,
    signing_secret_ref: str | None = None,
    idempotency_mode: WebhookIdempotencyMode = WebhookIdempotencyMode.HEADER,
    source_event_id_path: str | None = None,
) -> WebhookEndpoint:
    return WebhookEndpoint(
        id=uuid4(),
        tenant_id=uuid4(),
        source="website_form",
        endpoint_key=endpoint_key,
        auth_mode=auth_mode,
        token_hash=token_hash,
        signing_secret_ref=signing_secret_ref,
        idempotency_mode=idempotency_mode,
        source_event_id_path=source_event_id_path,
        status="active",
    )


def _build_app(
    endpoints: list[WebhookEndpoint],
    *,
    rate_limit: int = 60,
    max_payload_bytes: int = 64 * 1024,
    writer: FakeSourceEventWriter | None = None,
) -> FastAPI:
    settings = Settings(
        environment="test",
        database_url=TEST_DATABASE_URL,
        webhook_rate_limit_requests=rate_limit,
        webhook_max_payload_bytes=max_payload_bytes,
        _env_file=None,
    )
    app = create_app(settings=settings, readiness_probe=StubReadinessProbe())
    app.state.webhook_endpoint_repository = FakeEndpointRepository(endpoints)
    app.state.webhook_event_writer = writer or FakeSourceEventWriter()
    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")


def _hmac_endpoint(endpoint_key: str = "wh_hmac") -> WebhookEndpoint:
    return _endpoint(
        endpoint_key=endpoint_key,
        auth_mode=WebhookAuthMode.HMAC_SHA256,
        signing_secret_ref=SECRET_REF,
    )


def _bearer_endpoint(endpoint_key: str = "wh_bearer") -> WebhookEndpoint:
    return _endpoint(
        endpoint_key=endpoint_key,
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
    )


def _signed_headers(
    *,
    timestamp: datetime | None = None,
    signature: str | None = None,
    idempotency_key: str | None = "evt-1",
) -> dict[str, str]:
    issued_at = timestamp or datetime.now(UTC)
    headers = {
        "content-type": "application/json",
        "x-clientflow-signature": signature or f"sha256={sign_hmac_sha256(SECRET, BODY)}",
        "x-clientflow-timestamp": issued_at.isoformat(),
    }
    if idempotency_key is not None:
        headers["idempotency-key"] = idempotency_key
    return headers


async def _post(
    app: FastAPI,
    endpoint_key: str,
    *,
    body: bytes = BODY,
    headers: dict[str, str],
    content_type: str = "application/json",
) -> tuple[int, dict[str, object], str]:
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            content=body,
            headers=dict(headers, **{"content-type": content_type}),
        )
    payload = response.json() if response.content else {}
    return response.status_code, payload, response.text


@pytest.fixture(autouse=True)
def _signing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_REF, SECRET)


async def test_valid_hmac_delivery_is_accepted() -> None:
    app = _build_app([_hmac_endpoint()])

    status, payload, text = await _post(app, "wh_hmac", headers=_signed_headers())

    assert status == 202
    assert payload["status"] == "accepted"
    assert payload["endpoint_key"] == "wh_hmac"
    assert payload["event_id"]
    assert SECRET not in text


async def test_accepted_delivery_is_written_before_acknowledgement() -> None:
    writer = FakeSourceEventWriter()
    endpoint = _hmac_endpoint()
    app = _build_app([endpoint], writer=writer)

    status, payload, _ = await _post(
        app,
        "wh_hmac",
        headers=dict(_signed_headers(), **{"X-Request-ID": "req-42"}),
    )

    assert status == 202
    assert writer.calls == 1
    accepted = writer.records[0]
    assert accepted.tenant_id == endpoint.tenant_id
    assert accepted.endpoint_id == endpoint.id
    assert accepted.source == endpoint.source
    assert accepted.request_id == "req-42"
    assert accepted.source_event_id == "evt-1"
    assert len(accepted.payload_hash) == 64
    assert "Alex Morgan" not in accepted.payload_hash


async def test_persistence_failure_returns_503_and_no_acknowledgement() -> None:
    writer = FakeSourceEventWriter(fail=True)
    app = _build_app([_hmac_endpoint()], writer=writer)

    status, payload, _ = await _post(app, "wh_hmac", headers=_signed_headers())

    assert status == 503
    assert payload["code"] == "event_persistence_failed"
    assert writer.calls == 1
    assert writer.records == []


async def test_valid_bearer_delivery_is_accepted_and_secret_is_not_echoed() -> None:
    app = _build_app([_bearer_endpoint()])

    status, payload, text = await _post(
        app,
        "wh_bearer",
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "evt-1",
        },
    )

    assert status == 202
    assert payload["status"] == "accepted"
    assert BEARER_TOKEN not in text


async def test_invalid_bearer_token_is_rejected() -> None:
    app = _build_app([_bearer_endpoint()])

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={"authorization": "Bearer wrong-token"},
    )

    assert status == 401
    assert payload["code"] == "invalid_credentials"


async def test_invalid_signature_is_rejected() -> None:
    app = _build_app([_hmac_endpoint()])

    status, payload, _ = await _post(
        app,
        "wh_hmac",
        headers=_signed_headers(signature="sha256=deadbeef"),
    )

    assert status == 401
    assert payload["code"] == "invalid_signature"


async def test_missing_credentials_are_rejected() -> None:
    app = _build_app([_hmac_endpoint()])

    status, payload, _ = await _post(app, "wh_hmac", headers={})

    assert status == 401
    assert payload["code"] == "missing_credentials"


async def test_expired_timestamp_is_rejected() -> None:
    app = _build_app([_hmac_endpoint()])

    status, payload, _ = await _post(
        app,
        "wh_hmac",
        headers=_signed_headers(timestamp=datetime.now(UTC) - timedelta(minutes=10)),
    )

    assert status == 401
    assert payload["code"] == "timestamp_expired"


async def test_replayed_signed_delivery_is_rejected() -> None:
    app = _build_app([_hmac_endpoint()])
    headers = _signed_headers()

    first_status, _, _ = await _post(app, "wh_hmac", headers=headers)
    second_status, payload, _ = await _post(app, "wh_hmac", headers=headers)

    assert first_status == 202
    assert second_status == 409
    assert payload["code"] == "replayed_request"


async def test_unknown_endpoint_is_not_found() -> None:
    app = _build_app([_hmac_endpoint()])

    status, payload, _ = await _post(app, "wh_missing", headers=_signed_headers())

    assert status == 404
    assert payload["code"] == "endpoint_not_found"


async def test_non_json_content_type_is_rejected() -> None:
    app = _build_app([_bearer_endpoint()])

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
        content_type="text/plain",
    )

    assert status == 415
    assert payload["code"] == "unsupported_media_type"


async def test_oversized_payload_is_rejected() -> None:
    app = _build_app([_bearer_endpoint()], max_payload_bytes=32)

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
    )

    assert status == 413
    assert payload["code"] == "payload_too_large"


async def test_invalid_schema_is_rejected() -> None:
    app = _build_app([_bearer_endpoint()])
    invalid_body = b'{"event_id":"evt-1"}'

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        body=invalid_body,
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
    )

    assert status == 422
    assert payload["code"] == "invalid_payload"


async def test_rate_limit_is_enforced_per_endpoint() -> None:
    app = _build_app([_bearer_endpoint()], rate_limit=1)

    first_status, _, _ = await _post(
        app,
        "wh_bearer",
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "evt-1",
        },
    )
    second_status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "evt-1",
        },
    )

    assert first_status == 202
    assert second_status == 429
    assert payload["code"] == "rate_limited"


async def test_payload_tenant_id_is_ignored_for_endpoint_tenant_resolution() -> None:
    endpoint = _bearer_endpoint()
    app = _build_app([endpoint])
    body = b'{"tenant_id":"attacker-tenant","lead":{"name":"Alex Morgan"}}'

    status, payload, text = await _post(
        app,
        "wh_bearer",
        body=body,
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "evt-tenant",
        },
    )

    assert status == 202
    assert payload["endpoint_key"] == endpoint.endpoint_key
    assert "attacker-tenant" not in text
    assert "tenant_id" not in payload


async def test_payload_field_identity_is_returned_when_configured() -> None:
    endpoint = _endpoint(
        endpoint_key="wh_payload_id",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path="metadata.form_id",
    )
    app = _build_app([endpoint])

    status, payload, _ = await _post(
        app,
        "wh_payload_id",
        body=b'{"metadata":{"form_id":"contact-us"},"lead":{"name":"Alex Morgan"}}',
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
    )

    assert status == 202
    assert payload["source_event_id"] == "contact-us"


async def test_missing_idempotency_key_is_rejected_before_persistence() -> None:
    writer = FakeSourceEventWriter()
    app = _build_app([_bearer_endpoint()], writer=writer)

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
    )

    assert status == 422
    assert payload["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert writer.calls == 0


async def test_blank_idempotency_key_is_rejected() -> None:
    writer = FakeSourceEventWriter()
    app = _build_app([_bearer_endpoint()], writer=writer)

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "   ",
        },
    )

    assert status == 422
    assert payload["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert writer.calls == 0


async def test_missing_payload_field_identity_is_rejected() -> None:
    endpoint = _endpoint(
        endpoint_key="wh_payload_id",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path="metadata.form_id",
    )
    writer = FakeSourceEventWriter()
    app = _build_app([endpoint], writer=writer)

    status, payload, _ = await _post(
        app,
        "wh_payload_id",
        body=b'{"metadata":{},"lead":{"name":"Alex Morgan"}}',
        headers={"authorization": f"Bearer {BEARER_TOKEN}"},
    )

    assert status == 422
    assert payload["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert writer.calls == 0


async def test_duplicate_delivery_returns_existing_event_reference() -> None:
    writer = FakeSourceEventWriter(duplicate=True)
    app = _build_app([_bearer_endpoint()], writer=writer)

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "evt-1",
        },
    )

    assert status == 200
    assert payload["status"] == "already_accepted"
    assert payload["duplicate"] is True
    assert payload["event_id"]


async def test_changed_fingerprint_for_same_key_is_a_conflict() -> None:
    writer = FakeSourceEventWriter(conflict=True)
    app = _build_app([_bearer_endpoint()], writer=writer)

    status, payload, _ = await _post(
        app,
        "wh_bearer",
        headers={
            "authorization": f"Bearer {BEARER_TOKEN}",
            "idempotency-key": "evt-1",
        },
    )

    assert status == 409
    assert payload["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert writer.records == []
