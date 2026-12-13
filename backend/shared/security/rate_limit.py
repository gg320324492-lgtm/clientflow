"""Process-local fixed-window rate limiting.

A fixed-window counter bounds unauthenticated request floods without adding
Redis or another runtime service (explicitly out of scope). Limits are keyed
by an arbitrary string so callers choose the scope (client IP + route, tenant,
endpoint, ...).

Boundary: coordination across API replicas is out of scope; this limiter is
process-local, so multi-instance deployments enforce the limit per instance.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class FixedWindowRateLimiter:
    """Allow ``limit`` requests per ``window_seconds`` for each key."""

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

    def _prune(self, now: float) -> None:
        expired = [key for key, (start, _) in self._windows.items() if now - start >= self._window]
        for key in expired:
            del self._windows[key]
