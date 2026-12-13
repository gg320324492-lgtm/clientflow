"""Sign-in rate limiting and security audit events (CF-180, F-04/F-06).

Requires PostgreSQL, like the rest of the auth route suite; skips otherwise.
"""

import asyncio
import logging

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.contracts import ProviderIdentity
from backend.identity.auth.provider import (
    DEFAULT_MOCK_EMAIL,
    MockIdentityProvider,
)
from backend.identity.models import User
from tests.conftest import StubReadinessProbe

pytestmark = pytest.mark.integration

REDIRECT_URI = "https://api.test/auth/callback"
AUDIT_LOGGER = "clientflow.security.auth"


def _build_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
    **overrides: object,
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
        **overrides,
    )
    return create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )


def _client(app: FastAPI, *, host: str = "127.0.0.1") -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app, client=(host, 23456)),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def test_login_is_rate_limited_after_the_window_budget(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    app = _build_app(auth_session_factory, auth_rate_limit_requests=2)

    async with _client(app) as client:
        assert (await client.get("/auth/login")).status_code == 303
        assert (await client.get("/auth/login")).status_code == 303
        limited = await client.get("/auth/login")

    assert limited.status_code == 429
    assert limited.headers["content-type"] == "application/problem+json"
    assert limited.json()["code"] == "rate_limited"


async def test_rate_limit_is_keyed_by_client_ip_and_route(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    app = _build_app(auth_session_factory, auth_rate_limit_requests=1)

    async with (
        _client(app, host="203.0.113.10") as first,
        _client(app, host="203.0.113.11") as second,
    ):
        assert (await first.get("/auth/login")).status_code == 303
        assert (await first.get("/auth/login")).status_code == 429
        # A different peer keeps its own budget.
        assert (await second.get("/auth/login")).status_code == 303
        # The callback route has its own counter, so it is not limited by login.
        assert (await first.get("/auth/callback")).status_code == 400


async def test_rate_limit_window_recovers(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    app = _build_app(
        auth_session_factory,
        auth_rate_limit_requests=1,
        auth_rate_limit_window_seconds=1,
    )

    async with _client(app) as client:
        assert (await client.get("/auth/login")).status_code == 303
        assert (await client.get("/auth/login")).status_code == 429
        await asyncio.sleep(1.05)
        assert (await client.get("/auth/login")).status_code == 303


async def test_successful_sign_in_is_audited_without_personal_data(
    auth_session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _build_app(auth_session_factory, auth_rate_limit_requests=50)
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)

    async with _client(app) as client:
        login = await client.get("/auth/login")
        assert login.status_code == 303
        callback = await client.get(login.headers["location"])
        assert callback.status_code == 303

        cookie_values = [
            raw.split(";", 1)[0].split("=", 1)[1] for raw in callback.headers.get_list("set-cookie")
        ]

    logged = caplog.text
    assert "event=login_started" in logged
    assert "event=callback_succeeded" in logged
    for value in cookie_values:
        assert value not in logged
    assert DEFAULT_MOCK_EMAIL not in logged
    assert "mock-authorization-code" not in logged
    assert "cf_session" not in logged


async def test_rejected_callback_is_audited(
    auth_session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _build_app(auth_session_factory)
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)

    async with _client(app) as client:
        rejected = await client.get(
            "/auth/callback",
            params={"code": "some-code", "state": "forged-state"},
        )

    assert rejected.status_code == 400
    assert "event=callback_rejected" in caplog.text
    assert "reason=auth_state_invalid" in caplog.text
    assert "forged-state" not in caplog.text


async def test_rate_limit_trigger_is_audited(
    auth_session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _build_app(auth_session_factory, auth_rate_limit_requests=1)
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)

    async with _client(app) as client:
        assert (await client.get("/auth/login")).status_code == 303
        assert (await client.get("/auth/login")).status_code == 429

    assert "event=login_rate_limited" in caplog.text
    assert "outcome=rate_limited" in caplog.text


async def test_oversized_provider_subject_is_rejected_before_writing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _build_app(auth_session_factory)
    oversized = "s" * 300
    app.state.identity_provider = MockIdentityProvider(
        callback_url=REDIRECT_URI,
        identity=ProviderIdentity(
            subject=oversized,
            email="oversized@example.test",
            email_verified=True,
            display_name="Oversized",
        ),
    )
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)

    async with _client(app) as client:
        login = await client.get("/auth/login")
        assert login.status_code == 303
        callback = await client.get(login.headers["location"])

    assert callback.status_code == 400
    assert callback.json()["code"] == "invalid_identity_claims"
    async with auth_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == 0
    assert "reason=invalid_identity_claims" in caplog.text
    assert oversized not in caplog.text
    assert "oversized@example.test" not in caplog.text
