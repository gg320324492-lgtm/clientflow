"""Signed-delivery replay guard (CF-021).

A signature is valid for the whole timestamp tolerance window, so a captured
delivery could otherwise be replayed. This process-local cache remembers
``(endpoint_id, signature)`` pairs for the replay window and rejects a second
use.

Boundary: the cache is intentionally in-memory. Durable, cross-instance replay
and idempotency records are CF-023's operation ledger; this guard closes the
gap for a single API process and never claims exactly-once delivery
(ADR-005).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class ReplayGuard:
    """Remember signed deliveries until their timestamp window has closed."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("Replay cache TTL must be positive.")
        self._ttl = ttl_seconds
        self._clock = clock
        self._seen: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def register(self, *, endpoint_key: str, signature: str) -> bool:
        """Record a verified signature; return ``False`` when already seen."""
        now = self._clock()
        cache_key = (endpoint_key, signature)
        with self._lock:
            self._prune(now)
            if cache_key in self._seen:
                return False
            self._seen[cache_key] = now + self._ttl
            return True

    def _prune(self, now: float) -> None:
        expired = [key for key, expires_at in self._seen.items() if expires_at <= now]
        for key in expired:
            del self._seen[key]
