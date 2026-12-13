"""Per-request correlation and structured access logging (M9).

Every HTTP request gets a ``request_id``. An inbound ``X-Request-ID`` is reused
only when it is a bounded, safe token; otherwise the middleware generates one.
The id is:

* stored in ``request.state.request_id`` so error handlers and route code can
  read it;
* echoed as the ``X-Request-ID`` response header;
* included in the RFC 7807 error payload by :mod:`apps.api.problems`.

The middleware emits exactly one access line per request. It logs the method,
path (never the query string), status and duration, plus the tenant id once an
authenticated tenant context was resolved. Headers, cookies, CSRF tokens,
authorization values and request bodies are never read for logging.

The token in ``/api/v1/unsubscribe/{token}`` is a bearer capability carried in
the path, so the logged path is redacted to a fixed marker (CF-183, CF-181 L2):
an access log, log shipper or scanner cannot turn a log line into a working
unsubscribe link.

``/health/live`` and ``/health/ready`` are logged at DEBUG so container probes
do not drown a pilot's INFO log.
"""

from __future__ import annotations

import logging
import re
import time
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.shared.logging import ACCESS_LOGGER_NAME

REQUEST_ID_HEADER = "X-Request-ID"

#: Conservative token shape: bounded length, no whitespace or control bytes.
_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,64}")

#: Probe endpoints are noisy; keep them out of INFO.
_QUIET_PATHS = frozenset({"/health/live", "/health/ready"})

#: Unsubscribe tokens are bearer capabilities in the path; never log them.
_UNSUBSCRIBE_PATH_PREFIX = "/api/v1/unsubscribe/"

_ACCESS_LOGGER = logging.getLogger(ACCESS_LOGGER_NAME)


def redact_logged_path(path: str) -> str:
    """Return a log-safe path with any unsubscribe token removed."""

    if path.startswith(_UNSUBSCRIBE_PATH_PREFIX):
        return f"{_UNSUBSCRIBE_PATH_PREFIX}[redacted]"
    return path


def request_id_from_scope(scope: Scope) -> str | None:
    """Return the request id assigned by the middleware, if any."""

    state = scope.get("state")
    if not isinstance(state, dict):
        return None
    value = state.get("request_id")
    return value if isinstance(value, str) else None


def _inbound_request_id(scope: Scope) -> str | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == b"x-request-id":
            decoded: str = value.decode("latin-1").strip()
            if _REQUEST_ID_PATTERN.fullmatch(decoded):
                return decoded
            return None
    return None


class RequestContextMiddleware:
    """Assign a request id and write one JSON access line per request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _inbound_request_id(scope) or uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        method = scope.get("method", "")
        path = scope.get("path", "")
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                response_started = True
                headers = [
                    (name, value)
                    for name, value in message.get("headers") or []
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            _log_access(
                scope=scope,
                request_id=request_id,
                method=method,
                path=path,
                status=500,
                started=started,
                level=logging.ERROR,
                exc_info=True,
            )
            raise
        else:
            level = logging.DEBUG if path in _QUIET_PATHS else logging.INFO
            _log_access(
                scope=scope,
                request_id=request_id,
                method=method,
                path=path,
                status=status_code if response_started else 500,
                started=started,
                level=level,
            )


def _log_access(
    *,
    scope: Scope,
    request_id: str,
    method: str,
    path: str,
    status: int,
    started: float,
    level: int,
    exc_info: bool = False,
) -> None:
    tenant_id = (scope.get("state") or {}).get("tenant_id")
    safe_path = redact_logged_path(path)
    extra: dict[str, object] = {
        "event": "http_request",
        "request_id": request_id,
        "method": method,
        "path": safe_path,
        "status": status,
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
    }
    if tenant_id is not None:
        extra["tenant_id"] = str(tenant_id)
    _ACCESS_LOGGER.log(
        level,
        f"{method} {safe_path} -> {status}",
        extra=extra,
        exc_info=exc_info,
    )
