"""Ingress resource limits for provider webhooks (CF-183, CF-181 M1).

These are ASGI-level tests: no database row is written because every case is
rejected before the service touches a session. They prove:

* an oversized body is rejected with ``413`` before signature verification;
* a provider exceeding its per-IP budget gets ``429`` without leaking secrets;
* an unsupported provider is rejected with the same generic ``401`` as the
  service, so route and service whitelists cannot drift.
"""

from __future__ import annotations

from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_db_session
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.communication.webhooks import (
    EmailWebhookService,
    ProviderWebhookConfig,
    StaticWebhookConfigResolver,
)
from tests.conftest import StubReadinessProbe

_PROVIDER = "sparkpost"


async def _no_db_session():
    """Every case here is rejected before a query; no real session is needed."""

    yield None


def _app(**overrides: object) -> FastAPI:
    settings = Settings(
        environment="test",
        _env_file=None,
        **overrides,  # type: ignore[arg-type]
    )
    app = create_app(settings=settings, readiness_probe=StubReadinessProbe())
    app.dependency_overrides[get_db_session] = _no_db_session
    return app


async def _post(app: FastAPI, path: str, *, content: bytes, headers: dict[str, str] | None = None):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        return await client.post(path, content=content, headers=headers or {})


async def test_oversized_body_is_rejected_before_signature_work() -> None:
    app = _app(webhook_max_payload_bytes=32)

    response = await _post(
        app,
        f"/api/v1/webhooks/email/{_PROVIDER}",
        content=b"x" * 64,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["code"] == "webhook_payload_too_large"


async def test_body_at_the_limit_still_reaches_authentication() -> None:
    app = _app(webhook_max_payload_bytes=32)
    app.state.email_webhook_service = EmailWebhookService(
        config_resolver=StaticWebhookConfigResolver(
            {_PROVIDER: ProviderWebhookConfig(provider=_PROVIDER, tenant_id=uuid4(), secret="s")}
        )
    )

    response = await _post(
        app,
        f"/api/v1/webhooks/email/{_PROVIDER}",
        content=b"x" * 32,
        headers={"content-type": "application/json"},
    )

    # No signature headers: the delivery proceeds past the size gate and fails
    # authentication, proving the limit itself did not reject it.
    assert response.status_code == 401
    assert response.json()["code"] == "webhook_signature_missing"


async def test_provider_is_rate_limited_per_ip_and_route() -> None:
    app = _app(communication_webhook_rate_limit_requests=1)
    path = f"/api/v1/webhooks/email/{_PROVIDER}"

    first = await _post(app, path, content=b"{}")
    second = await _post(app, path, content=b"{}")

    assert first.status_code == 401
    assert second.status_code == 429
    body = second.json()
    assert body["code"] == "webhook_rate_limited"
    rendered = str(body)
    for secret in ("secret", "signature", "tenant"):
        assert secret not in rendered


async def test_unsupported_provider_is_rejected_with_a_generic_401() -> None:
    app = _app()
    # Even if an operator mistakenly configures an unsupported provider, the
    # route's shared whitelist rejects it before the service is reached.
    app.state.email_webhook_service = EmailWebhookService(
        config_resolver=StaticWebhookConfigResolver(
            {"sendgrid": ProviderWebhookConfig(provider="sendgrid", tenant_id=uuid4(), secret="s")}
        )
    )

    response = await _post(
        app,
        "/api/v1/webhooks/email/sendgrid",
        content=b"x" * 1024,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "webhook_unauthorized"
