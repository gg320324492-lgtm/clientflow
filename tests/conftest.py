"""Shared test fixtures. Synthetic values only; no database is required."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers identity tables)
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.database.urls import database_url_from_environment

TEST_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test"
)
AUTH_SCHEMA_NAME = "auth_route_test"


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
    url = database_url_from_environment()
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
