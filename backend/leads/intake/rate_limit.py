"""Per-endpoint ingress rate limiting (CF-021).

The implementation lives in :mod:`backend.shared.security.rate_limit` since
CF-180 reuses it for the authentication routes. This module keeps the original
import path for webhook intake callers.

Boundary: coordination across API replicas and per-tenant budgets belong to the
later platform work in the security threat model; this limiter is
process-local.
"""

from backend.shared.security.rate_limit import FixedWindowRateLimiter

__all__ = ["FixedWindowRateLimiter"]
