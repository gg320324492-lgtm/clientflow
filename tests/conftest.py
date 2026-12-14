"""Shared test fixtures. Synthetic values only; no database is required."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers identity tables)
from apps.api.dependencies import get_current_session
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.contracts import (
    AuthenticatedUser,
    ResolvedSession,
    SessionSnapshot,
)
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.security.tokens import hash_token

# CI owns ``clientflow_test``. A developer running several worktrees in
# parallel points this at their own database (for example
# ``clientflow_test2``) with ``CLIENTFLOW_TEST_DATABASE_URL`` so the suites do
# not fight over one schema. CI sets ``DATABASE_URL``; the final fallback is a
# worktree-isolated local database.
DEFAULT_TEST_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test2"
)


def test_database_url() -> str:
    """Resolve the throw-away integration database.

    Priority: ``CLIENTFLOW_TEST_DATABASE_URL`` (parallel worktrees) →
    ``DATABASE_URL`` (CI) → local ``clientflow_test2``. Every integration
    suite must resolve the database through this helper so CI and parallel
    worktrees agree on one database.
    """
    return (
        os.environ.get("CLIENTFLOW_TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or DEFAULT_TEST_DATABASE_URL
    )


TEST_DATABASE_URL = test_database_url()
AUTH_SCHEMA_NAME = "auth_route_test"

# Synthetic CSRF material for tests that fake the authentication boundary.
CSRF_TOKEN = "test-csrf-token"
CSRF_USER_ID = UUID("99999999-9999-4999-8999-999999999999")

# Route suites build secure apps (``session_cookie_secure=True``), so the
# effective cookie names carry the ``__Host-`` prefix (CF-179). Deriving them
# from Settings keeps tests in sync with the configuration instead of
# duplicating the prefix.
_SECURE_TEST_SETTINGS = Settings(environment="test", session_cookie_secure=True, _env_file=None)
TEST_SESSION_COOKIE_NAME = _SECURE_TEST_SETTINGS.effective_session_cookie_name
TEST_CSRF_COOKIE_NAME = _SECURE_TEST_SETTINGS.effective_csrf_cookie_name


def install_csrf_session(app: FastAPI, *, token: str = CSRF_TOKEN) -> None:
    """Bind a synthetic session so ``require_csrf`` can validate the token.

    Only the session resolver is replaced; the real CSRF dependency still runs
    and compares the header, the cookie and the session hash.
    """
    now = datetime.now(UTC)
    resolved = ResolvedSession(
        session=SessionSnapshot(
            id=UUID("88888888-8888-4888-8888-888888888888"),
            user_id=CSRF_USER_ID,
            csrf_hash=hash_token(token),
            created_at=now,
            last_seen_at=now,
            absolute_expires_at=now + timedelta(hours=8),
            idle_expires_at=now + timedelta(hours=1),
            revoked_at=None,
            revoked_reason=None,
        ),
        user=AuthenticatedUser(
            id=CSRF_USER_ID,
            email="owner@example.test",
            display_name="Synthetic Owner",
        ),
    )
    app.dependency_overrides[get_current_session] = lambda: resolved


class CsrfAsyncClient(AsyncClient):
    """AsyncClient that echoes the session cookie like the SPA client does.

    After login the app sets the configured CSRF cookie; the SPA copies that
    value into ``X-CSRF-Token`` for every unsafe method. Tests that exercise a
    *missing* or *wrong* header keep using a plain ``AsyncClient``.
    """

    def _csrf_cookie_name(self) -> str:
        """Read the effective name from the app bound to the transport."""
        transport = getattr(self, "_transport", None)
        app = getattr(transport, "app", None)
        settings: Settings | None = getattr(getattr(app, "state", None), "settings", None)
        if settings is not None:
            return settings.effective_csrf_cookie_name
        return TEST_CSRF_COOKIE_NAME

    async def send(self, request, **kwargs):  # type: ignore[no-untyped-def]
        if (
            request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
            and "x-csrf-token" not in request.headers
        ):
            token = self.cookies.get(self._csrf_cookie_name())
            if token:
                request.headers["X-CSRF-Token"] = token
        return await super().send(request, **kwargs)


def csrf_client(
    app: FastAPI,
    *,
    token: str = CSRF_TOKEN,
    base_url: str = "http://testserver",
) -> AsyncClient:
    """Build a client that echoes the session CSRF token like the SPA does."""
    settings: Settings = app.state.settings
    client = AsyncClient(transport=ASGITransport(app=app), base_url=base_url)
    client.cookies.set(settings.effective_csrf_cookie_name, token)
    client.headers["X-CSRF-Token"] = token
    return client


class StubReadinessProbe:
    """Deterministic readiness probe controlled by the test."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    async def check(self) -> None:
        self.calls += 1
        if self.fail:
            raise ConnectionError("simulated dependency outage")


def build_app(probe: StubReadinessProbe) -> FastAPI:
    """Create the ASGI app with test settings and an injected probe."""
    settings = Settings(
        environment="test",
        database_url=TEST_DATABASE_URL,
        _env_file=None,
    )
    return create_app(settings=settings, readiness_probe=probe)


@pytest.fixture
def readiness_probe() -> StubReadinessProbe:
    return StubReadinessProbe()


@pytest.fixture
async def client(readiness_probe: StubReadinessProbe) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=build_app(readiness_probe))
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


@pytest.fixture
async def auth_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a session factory bound to a throw-away schema.

    Tests skip when no PostgreSQL is reachable, matching the identity suite.
    """
    url = test_database_url()
    admin_engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {AUTH_SCHEMA_NAME} CASCADE"))
            await connection.execute(text(f"CREATE SCHEMA {AUTH_SCHEMA_NAME}"))
    except Exception:
        await admin_engine.dispose()
        pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": AUTH_SCHEMA_NAME}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield create_session_factory(engine)
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {AUTH_SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()
