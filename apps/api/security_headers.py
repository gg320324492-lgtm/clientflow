"""Uniform security response headers for API and page responses (CF-179).

The API mostly answers JSON, but two browser-facing responses exist: the
redirects around login/logout and the development-only interactive docs. The
same minimal header set is safe for both, so it is applied at the ASGI layer
before any route runs.

``Content-Security-Policy`` is deliberately limited to ``frame-ancestors``:
a full policy would have to enumerate every Swagger UI asset and is out of
scope. Frame embedding is blocked by both the CSP directive and the legacy
``X-Frame-Options`` header for older browsers.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "frame-ancestors 'none'"),
    ("Referrer-Policy", "no-referrer"),
)

# Only sent when the deployment terminates HTTPS and the session cookie is
# configured as Secure. Plain-HTTP responses must never advertise HSTS.
HSTS_VALUE = "max-age=31536000; includeSubDomains"


class SecurityHeadersMiddleware:
    """Attach security headers to every HTTP response."""

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS:
                    headers.setdefault(name, value)
                if self.hsts:
                    headers.setdefault("Strict-Transport-Security", HSTS_VALUE)
            await send(message)

        await self.app(scope, receive, send_with_headers)
