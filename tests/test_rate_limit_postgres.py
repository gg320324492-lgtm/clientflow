"""Integration tests for the shared PostgreSQL rate limiter (CF-205).

Requires PostgreSQL, like the other integration suites; skips otherwise.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.security.rate_limit import PostgresFixedWindowRateLimiter
from backend.shared.security.rate_limit_models import RateLimitWindow
from tests.conftest import StubReadinessProbe
from tests.conftest import test_database_url as resolve_test_database_url

pytestmark = pytest.mark.integration

SCHEMA_NAME = "rate_limit_test"


@pytest.fixture
async def rate_limit_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a session factory bound to a throw-away schema."""
    url = resolve_test_database_url()
    admin_engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
            await connection.execute(text(f"CREATE SCHEMA {SCHEMA_NAME}"))
    except Exception:
        await admin_engine.dispose()
        pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA_NAME}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield create_session_factory(engine)
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()


async def test_counts_within_window_and_rejects_excess(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    limiter = PostgresFixedWindowRateLimiter(
        limit=2,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: 1_700_000_000.0,
    )

    assert await limiter.aallow("login:203.0.113.10") is True
    assert await limiter.aallow("login:203.0.113.10") is True
    assert await limiter.aallow("login:203.0.113.10") is False
    # A different key has its own counter.
    assert await limiter.aallow("callback:203.0.113.10") is True


async def test_window_rollover_resets_the_counter(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = [1_700_000_000.0]
    limiter = PostgresFixedWindowRateLimiter(
        limit=1,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: now[0],
    )

    assert await limiter.aallow("key") is True
    assert await limiter.aallow("key") is False

    now[0] += 60.0
    assert await limiter.aallow("key") is True
    assert await limiter.aallow("key") is False


async def test_two_limiter_instances_share_one_counter(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first = PostgresFixedWindowRateLimiter(
        limit=5,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: 1_700_000_000.0,
    )
    second = PostgresFixedWindowRateLimiter(
        limit=5,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: 1_700_000_000.0,
    )

    results = await asyncio.gather(
        *(first.aallow("shared") for _ in range(10)),
        *(second.aallow("shared") for _ in range(10)),
    )

    assert sum(1 for allowed in results if allowed) == 5
    assert results.count(False) == 15


async def test_expired_windows_are_pruned(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    limiter = PostgresFixedWindowRateLimiter(
        limit=1,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: 1_700_000_000.0,
    )
    assert await limiter.aallow("expired") is True

    async with rate_limit_session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE rate_limit_window SET expires_at = to_timestamp(1699999000)")
        )

    deleted = await limiter.prune_expired(now=1_700_100_000.0)
    assert deleted == 1

    async with rate_limit_session_factory() as session:
        remaining = await session.scalar(select(func.count()).select_from(RateLimitWindow))
    assert remaining == 0


async def test_prune_keeps_live_rows(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    limiter = PostgresFixedWindowRateLimiter(
        limit=10,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: 1_700_000_000.0,
    )
    assert await limiter.aallow("live") is True

    assert await limiter.prune_expired(now=1_700_000_000.0) == 0

    async with rate_limit_session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(RateLimitWindow))
    assert count == 1


async def test_two_app_instances_share_auth_budget(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    def build_app() -> object:
        settings = Settings(
            environment="test",
            auth_provider="mock",
            auth_success_redirect_url="/auth/me",
            workos_redirect_uri="https://api.test/auth/callback",
            session_cookie_secure=True,
            session_secret="test-only-session-secret",
            rate_limit_store="postgres",
            auth_rate_limit_requests=2,
            auth_rate_limit_window_seconds=3600,
            _env_file=None,
        )
        return create_app(
            settings=settings,
            readiness_probe=StubReadinessProbe(),
            session_factory=rate_limit_session_factory,
        )

    first_app = build_app()
    second_app = build_app()

    def client(app: object) -> AsyncClient:
        return AsyncClient(
            transport=ASGITransport(app=app, client=("127.0.0.1", 23456)),  # type: ignore[arg-type]
            base_url="https://api.test",
            follow_redirects=False,
        )

    async with client(first_app) as first, client(second_app) as second:
        assert (await first.get("/auth/login")).status_code == 303
        assert (await second.get("/auth/login")).status_code == 303
        limited = await first.get("/auth/login")

    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"


async def test_prune_after_cleanup_removes_stale_rows(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The opportunistic prune in ``aallow`` drops rows expired long ago."""
    limiter = PostgresFixedWindowRateLimiter(
        limit=5,
        window_seconds=60,
        session_factory=rate_limit_session_factory,
        clock=lambda: 1_700_100_000.0,
    )
    async with rate_limit_session_factory() as session, session.begin():
        await session.execute(
            RateLimitWindow.__table__.insert(),
            [
                {
                    "bucket_key": "stale",
                    "window_start": datetime(2023, 11, 14, 0, 0, tzinfo=UTC),
                    "count": 1,
                    "expires_at": datetime(2023, 11, 14, 0, 1, tzinfo=UTC),
                }
            ],
        )

    assert await limiter.aallow("fresh") is True

    async with rate_limit_session_factory() as session:
        keys = list(await session.scalars(select(RateLimitWindow.bucket_key)))
    assert keys == ["fresh"]


async def test_delete_helper_is_scoped(
    rate_limit_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with rate_limit_session_factory() as session, session.begin():
        await session.execute(delete(RateLimitWindow))
        await session.execute(
            RateLimitWindow.__table__.insert(),
            [
                {
                    "bucket_key": "keep",
                    "window_start": datetime(2030, 1, 1, 0, 0, tzinfo=UTC),
                    "count": 1,
                    "expires_at": datetime(2030, 1, 1, 0, 1, tzinfo=UTC),
                }
            ],
        )
    async with rate_limit_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RateLimitWindow)) == 1
