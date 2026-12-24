"""Fixed-window rate limiting with a process-local or shared PostgreSQL store.

A fixed-window counter bounds unauthenticated request floods without adding
Redis or another runtime service (explicitly out of scope). Limits are keyed
by an arbitrary string so callers choose the scope (client IP + route, tenant,
endpoint, ...).

Two stores implement :class:`AsyncRateLimiter`:

* :class:`FixedWindowRateLimiter` — in-process dictionary, the default. It is
  cheap and sufficient for a single instance and for tests, but with more than
  one API replica each replica enforces its own budget.
* :class:`PostgresFixedWindowRateLimiter` — one row per key in
  ``rate_limit_window`` updated with a single atomic ``INSERT ... ON CONFLICT
  DO UPDATE``. Windows are aligned to the epoch so every replica agrees on the
  boundary, and state is shared across replicas (CF-205).

Whenever the shared store cannot be reached, the limiter fails **open** by
default (allows the request and logs a warning): a database outage already
degrades the protected endpoint, and turning it into a 429 lockout would deny
legitimate sign-ins and webhook deliveries too. Operators who prefer a hard
stop can set ``RATE_LIMIT_FAIL_OPEN=false`` to fail closed instead.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, cast, runtime_checkable

from sqlalchemy import delete, text
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.shared.security.rate_limit_models import RateLimitWindow

__all__ = [
    "AsyncRateLimiter",
    "FixedWindowRateLimiter",
    "PostgresFixedWindowRateLimiter",
    "RateLimitStore",
    "build_rate_limiter",
]

logger = logging.getLogger("clientflow.security.rate_limit")

RateLimitStore = Literal["memory", "postgres"]

#: Extra time an expired window row is kept before pruning. It keeps the row
#: visible to the last in-flight request of the window it belonged to.
_EXPIRED_RETENTION_SECONDS = 60.0
_DEFAULT_PRUNE_INTERVAL_SECONDS = 60.0

#: Atomic counter update. The CASE handles three cases without a race:
#: the incoming request is for a newer window (reset to 1), the same window
#: (increment) or a stale window that arrived late (leave the newer count
#: untouched). GREATEST keeps ``window_start`` monotonic.
_UPSERT_WINDOW_SQL = text(
    """
    INSERT INTO rate_limit_window (bucket_key, window_start, count, expires_at)
    VALUES (:bucket_key, :window_start, 1, :expires_at)
    ON CONFLICT (bucket_key) DO UPDATE SET
        count = CASE
            WHEN rate_limit_window.window_start < EXCLUDED.window_start THEN 1
            WHEN rate_limit_window.window_start = EXCLUDED.window_start
                THEN rate_limit_window.count + 1
            ELSE rate_limit_window.count
        END,
        window_start = GREATEST(rate_limit_window.window_start, EXCLUDED.window_start),
        expires_at = GREATEST(rate_limit_window.expires_at, EXCLUDED.expires_at)
    RETURNING count
    """
)


@runtime_checkable
class AsyncRateLimiter(Protocol):
    """Rate limiter interface awaited by API routes and services."""

    async def aallow(self, key: str) -> bool:
        """Count one request for ``key`` and report whether it is allowed."""
        ...


class FixedWindowRateLimiter:
    """Allow ``limit`` requests per ``window_seconds`` for each key.

    Process-local: state lives in this instance only. Kept as the default
    single-instance/test store and as the synchronous API used by domain code.
    """

    def __init__(
        self,
        *,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit <= 0:
            raise ValueError("Rate limit must be positive.")
        if window_seconds <= 0:
            raise ValueError("Rate limit window must be positive.")
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Count one request for ``key`` and report whether it is allowed."""
        now = self._clock()
        with self._lock:
            start, count = self._windows.get(key, (now, 0))
            if now - start >= self._window:
                start, count = now, 0
            allowed = count < self._limit
            count += 1
            self._windows[key] = (start, count)
            if len(self._windows) > 1024:
                self._prune(now)
            return allowed

    async def aallow(self, key: str) -> bool:
        """Async adapter so routes can await any :class:`AsyncRateLimiter`."""
        return self.allow(key)

    def _prune(self, now: float) -> None:
        expired = [key for key, (start, _) in self._windows.items() if now - start >= self._window]
        for key in expired:
            del self._windows[key]


class PostgresFixedWindowRateLimiter:
    """Fixed-window limiter backed by the shared ``rate_limit_window`` table.

    Windows are aligned to multiples of ``window_seconds`` since the Unix
    epoch, so every replica computes the same boundary from wall-clock time
    (``clock`` defaults to :func:`time.time` and is injectable for tests). Each
    request is one atomic UPSERT; concurrent requests across replicas therefore
    share a single counter and cannot exceed ``limit``.
    """

    def __init__(
        self,
        *,
        limit: int,
        window_seconds: float,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Callable[[], float] = time.time,
        fail_open: bool = True,
        prune_interval_seconds: float = _DEFAULT_PRUNE_INTERVAL_SECONDS,
    ) -> None:
        if limit <= 0:
            raise ValueError("Rate limit must be positive.")
        if window_seconds <= 0:
            raise ValueError("Rate limit window must be positive.")
        if prune_interval_seconds <= 0:
            raise ValueError("Prune interval must be positive.")
        self._limit = limit
        self._window = float(window_seconds)
        self._session_factory = session_factory
        self._clock = clock
        self._fail_open = fail_open
        self._prune_interval = prune_interval_seconds
        self._last_prune = float("-inf")

    async def aallow(self, key: str) -> bool:
        """Count one request for ``key`` and report whether it is allowed."""
        now = self._clock()
        window_start_epoch = int(now // self._window) * self._window
        window_start = datetime.fromtimestamp(window_start_epoch, tz=UTC)
        expires_at = window_start + timedelta(seconds=self._window + _EXPIRED_RETENTION_SECONDS)
        try:
            async with self._session_factory() as session, session.begin():
                result = await session.execute(
                    _UPSERT_WINDOW_SQL,
                    {
                        "bucket_key": key,
                        "window_start": window_start,
                        "expires_at": expires_at,
                    },
                )
                count = int(result.scalar_one())
                if now - self._last_prune >= self._prune_interval:
                    deleted = await self._delete_expired(session, now=now)
                    self._last_prune = now
                    if deleted:
                        logger.info(
                            "Pruned expired rate limit windows.",
                            extra={
                                "event": "rate_limit_windows_pruned",
                                "outcome": "pruned",
                            },
                        )
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.warning(
                "Rate limit store is unavailable; applying %s policy.",
                "fail-open" if self._fail_open else "fail-closed",
                extra={
                    "event": "rate_limit_store_unavailable",
                    "outcome": "fail_open" if self._fail_open else "fail_closed",
                    "error": type(exc).__name__,
                },
            )
            return self._fail_open
        return count <= self._limit

    async def prune_expired(self, *, now: float | None = None) -> int:
        """Delete rows whose window has expired; returns the deleted count.

        Called opportunistically from :meth:`aallow` at most once per
        ``prune_interval_seconds`` per replica. Also exposed for operators and
        tests that want to purge on demand.
        """
        current = self._clock() if now is None else now
        try:
            async with self._session_factory() as session, session.begin():
                return await self._delete_expired(session, now=current)
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.warning(
                "Failed to prune expired rate limit windows.",
                extra={
                    "event": "rate_limit_prune_failed",
                    "outcome": "failed",
                    "error": type(exc).__name__,
                },
            )
            return 0

    @staticmethod
    async def _delete_expired(session: AsyncSession, *, now: float) -> int:
        cutoff = datetime.fromtimestamp(now, tz=UTC)
        result = await session.execute(
            delete(RateLimitWindow).where(RateLimitWindow.expires_at < cutoff)
        )
        cursor = cast(CursorResult[Any], result)
        return int(cursor.rowcount or 0)


def build_rate_limiter(
    *,
    store: RateLimitStore,
    limit: int,
    window_seconds: float,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    fail_open: bool = True,
    clock: Callable[[], float] | None = None,
) -> AsyncRateLimiter:
    """Build the limiter selected by ``RATE_LIMIT_STORE``.

    ``memory`` keeps the historical process-local behaviour; ``postgres``
    requires a session factory so replicas share one counter table.
    """
    if store == "postgres":
        if session_factory is None:
            raise ValueError("The postgres rate limit store requires a session factory.")
        if clock is None:
            return PostgresFixedWindowRateLimiter(
                limit=limit,
                window_seconds=window_seconds,
                session_factory=session_factory,
                fail_open=fail_open,
            )
        return PostgresFixedWindowRateLimiter(
            limit=limit,
            window_seconds=window_seconds,
            session_factory=session_factory,
            fail_open=fail_open,
            clock=clock,
        )
    if clock is None:
        return FixedWindowRateLimiter(limit=limit, window_seconds=window_seconds)
    return FixedWindowRateLimiter(limit=limit, window_seconds=window_seconds, clock=clock)
