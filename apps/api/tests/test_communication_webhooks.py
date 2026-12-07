"""Route contracts for provider webhook ingress and unsubscribe (CF-108).

The webhook service and token consumer are faked at the dependency boundary;
the real routes, status mapping, problem responses and secret-leak checks run
without a database. The database behaviour is covered by the communication
suite.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_db_session
from apps.api.main import create_app
from apps.api.routers.communication_webhooks import (
    get_email_webhook_service,
    render_unsubscribe_page,
)
from apps.api.settings import Settings
from backend.communication.unsubscribe import UnsubscribeOutcome, UnsubscribeResult
from backend.communication.webhooks import (
    InvalidSignatureError,
    MissingSignatureError,
    WebhookConflictError,
    WebhookIngestOutcome,
    WebhookIngestResult,
    WebhookPayloadError,
    WebhookStorageError,
)

TEST_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test"
)
TOKEN = "opaque-synthetic-token-0001"


class FakeWebhookService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes, Mapping[str, str]]] = []
        self.result = WebhookIngestResult(
            outcome=WebhookIngestOutcome.ACCEPTED,
            event_id=uuid4(),
        )
        self.error: Exception | None = None

    async def ingest(
        self,
        session: object,
        *,
        provider: str,
        raw_body: bytes,
        headers: Mapping[str, str],
    ) -> WebhookIngestResult:
        del session
        self.calls.append((provider, raw_body, headers))
        if self.error is not None:
            raise self.error
        return self.result


class FakeSession:
    """Only used to satisfy the route dependency; faked consumer ignores it."""

    async def rollback(self) -> None:  # pragma: no cover - defensive
        return None


class FakeConsumer:
    def __init__(self, outcome: UnsubscribeOutcome) -> None:
        self.outcome = outcome
        self.tokens: list[str] = []

    async def __call__(self, session: object, *, token: str) -> UnsubscribeResult:
        del session
        self.tokens.append(token)
        return UnsubscribeResult(outcome=self.outcome)


def _settings() -> Settings:
    return Settings(environment="test", database_url=TEST_DATABASE_URL, _env_file=None)


async def _fake_session() -> AsyncIterator[FakeSession]:
    yield FakeSession()


def _build_app(*, service: FakeWebhookService | None = None) -> FastAPI:
    app = create_app(settings=_settings())
    if service is not None:
        app.dependency_overrides[get_email_webhook_service] = lambda: service
    app.dependency_overrides[get_db_session] = _fake_session
    return app


async def _client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def _headers() -> dict[str, str]:
    return {
        "X-ClientFlow-Timestamp": "1765022400",
        "X-ClientFlow-Signature": "sha256=00",
    }


async def test_accepted_delivery_returns_202() -> None:
    service = FakeWebhookService()
    app = _build_app(service=service)

    async for client in _client(app):
        response = await client.post(
            "/api/v1/webhooks/email/sparkpost",
            content=b'{"event_id": "evt-1", "event_type": "delivery"}',
            headers=_headers(),
        )

    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert "event_id" not in response.text
    assert service.calls[0][0] == "sparkpost"


async def test_duplicate_delivery_returns_200_without_reprocessing() -> None:
    service = FakeWebhookService()
    service.result = WebhookIngestResult(
        outcome=WebhookIngestOutcome.DUPLICATE,
        event_id=uuid4(),
    )
    app = _build_app(service=service)

    async for client in _client(app):
        response = await client.post(
            "/api/v1/webhooks/email/sparkpost",
            content=b"{}",
            headers=_headers(),
        )

    assert response.status_code == 200
    assert response.json() == {"status": "duplicate"}


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (MissingSignatureError(), 401, "webhook_signature_missing"),
        (InvalidSignatureError(), 401, "webhook_signature_invalid"),
        (WebhookPayloadError(), 422, "webhook_payload_invalid"),
        (WebhookConflictError(), 409, "webhook_event_conflict"),
        (WebhookStorageError(), 503, "webhook_storage_unavailable"),
    ],
)
async def test_domain_errors_map_to_problem_responses(
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    service = FakeWebhookService()
    service.error = error
    app = _build_app(service=service)

    sentinel = "confidential-payload-sentinel"
    async for client in _client(app):
        response = await client.post(
            "/api/v1/webhooks/email/sparkpost",
            content=f'{{"event_id": "{sentinel}"}}'.encode(),
            headers=_headers(),
        )

    assert response.status_code == status_code
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code
    assert sentinel not in response.text


async def test_unsubscribe_get_consumes_and_renders_safe_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    consumer = FakeConsumer(UnsubscribeOutcome.UNSUBSCRIBED)
    monkeypatch.setattr(
        "apps.api.routers.communication_webhooks.consume_unsubscribe_link",
        consumer,
    )
    app = _build_app()

    async for client in _client(app):
        response = await client.get(f"/api/v1/unsubscribe/{TOKEN}")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert response.headers["cache-control"] == "no-store"
    assert "unsubscribed" in response.text.lower()
    assert TOKEN not in response.text
    assert consumer.tokens == [TOKEN]


async def test_unsubscribe_repeat_is_explicit_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    consumer = FakeConsumer(UnsubscribeOutcome.ALREADY_USED)
    monkeypatch.setattr(
        "apps.api.routers.communication_webhooks.consume_unsubscribe_link",
        consumer,
    )
    app = _build_app()

    async for client in _client(app):
        response = await client.post(f"/api/v1/unsubscribe/{TOKEN}")

    assert response.status_code == 409
    assert response.json() == {"status": "already_used"}
    assert TOKEN not in response.text


async def test_unsubscribe_invalid_token_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    consumer = FakeConsumer(UnsubscribeOutcome.INVALID)
    monkeypatch.setattr(
        "apps.api.routers.communication_webhooks.consume_unsubscribe_link",
        consumer,
    )
    app = _build_app()

    async for client in _client(app):
        response = await client.post(f"/api/v1/unsubscribe/{TOKEN}")

    assert response.status_code == 410
    assert response.json() == {"status": "invalid"}
    assert TOKEN not in response.text


def test_rendered_pages_never_contain_secret_material() -> None:
    for outcome in UnsubscribeOutcome:
        page = render_unsubscribe_page(UnsubscribeResult(outcome=outcome))
        assert TOKEN not in page
        assert "recipient" not in page.lower()
        assert str(UUID(int=0)) not in page
