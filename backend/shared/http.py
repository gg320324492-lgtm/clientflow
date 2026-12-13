"""Shared request-body reading with a hard size limit (CF-183).

Unauthenticated ingress routes must not buffer an attacker-controlled body
before they authenticate it. :func:`read_limited_body` streams the request and
aborts as soon as either the declared ``Content-Length`` or the bytes actually
received exceed ``limit``. It is the one implementation the lead-intake and
provider-webhook routers share so the two paths cannot drift.
"""

from __future__ import annotations

from starlette.requests import Request


class RequestBodyTooLargeError(Exception):
    """The declared or streamed body exceeded the configured limit."""


class InvalidContentLengthError(Exception):
    """A ``Content-Length`` header was present but not a valid integer."""


async def read_limited_body(request: Request, limit: int) -> bytes:
    """Stream the body while refusing to buffer more than ``limit`` bytes."""

    if limit <= 0:
        raise ValueError("limit must be positive")

    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise RequestBodyTooLargeError()
        except ValueError as exc:
            raise InvalidContentLengthError() from exc

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise RequestBodyTooLargeError()
    return bytes(body)
