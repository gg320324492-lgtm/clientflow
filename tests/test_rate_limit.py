"""Unit tests for the fixed-window rate limiters (CF-180, CF-205)."""

from __future__ import annotations

import logging
from typing import Any, cast

import pytest
from sqlalchemy.exc import OperationalError

from backend.shared.security.rate_limit import (
    AsyncRateLimiter,
    FixedWindowRateLimiter,
    PostgresFixedWindowRateLimiter,
    build_rate_limiter,
)


class _BrokenSessionContext:
    async def __aenter__(self) -> None:
        raise OperationalError("SELECT 1", {}, OSError("database unreachable"))

    async def __aexit__(self, *args: object) -> bool:
        return False


def _broken_session_factory() -> Any:
    def factory() -> _BrokenSessionContext:
        return _BrokenSessionContext()

    return factory


def test_memory_limiter_allows_up_to_limit_then_rejects() -> None:
    now = [0.0]
    limiter = FixedWindowRateLimiter(limit=2, window_seconds=60, clock=lambda: now[0])

    assert limiter.allow("key") is True
    assert limiter.allow("key") is True
    assert limiter.allow("key") is False
    assert limiter.allow("other") is True

    now[0] = 60.0
    assert limiter.allow("key") is True


async def test_memory_limiter_async_adapter_matches_sync_behaviour() -> None:
    limiter = FixedWindowRateLimiter(limit=1, window_seconds=60)

    assert await limiter.aallow("key") is True
    assert await limiter.aallow("key") is False


async def test_postgres_limiter_fails_open_and_logs_when_store_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    limiter = PostgresFixedWindowRateLimiter(
        limit=1,
        window_seconds=60,
        session_factory=cast(Any, _broken_session_factory()),
        clock=lambda: 1_700_000_000.0,
        fail_open=True,
    )
    caplog.set_level(logging.WARNING, logger="clientflow.security.rate_limit")

    assert await limiter.aallow("key") is True

    records = [r for r in caplog.records if r.getMessage().startswith("Rate limit store")]
    assert len(records) == 1
    assert "fail-open" in records[0].getMessage()


async def test_postgres_limiter_fails_closed_when_configured(
    caplog: pytest.LogCaptureFixture,
) -> None:
    limiter = PostgresFixedWindowRateLimiter(
        limit=1,
        window_seconds=60,
        session_factory=cast(Any, _broken_session_factory()),
        clock=lambda: 1_700_000_000.0,
        fail_open=False,
    )
    caplog.set_level(logging.WARNING, logger="clientflow.security.rate_limit")

    assert await limiter.aallow("key") is False

    records = [r for r in caplog.records if r.getMessage().startswith("Rate limit store")]
    assert len(records) == 1
    assert "fail-closed" in records[0].getMessage()


def test_build_rate_limiter_defaults_to_memory() -> None:
    limiter = build_rate_limiter(store="memory", limit=1, window_seconds=60)
    assert isinstance(limiter, FixedWindowRateLimiter)
    assert isinstance(limiter, AsyncRateLimiter)


def test_build_rate_limiter_postgres_requires_session_factory() -> None:
    with pytest.raises(ValueError, match="session factory"):
        build_rate_limiter(store="postgres", limit=1, window_seconds=60)


@pytest.mark.parametrize(("limit", "window"), [(0, 60), (-1, 60), (1, 0), (1, -5)])
def test_postgres_limiter_validates_inputs(limit: int, window: float) -> None:
    with pytest.raises(ValueError):
        PostgresFixedWindowRateLimiter(
            limit=limit,
            window_seconds=window,
            session_factory=cast(Any, _broken_session_factory()),
        )
