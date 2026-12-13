"""Uniform security response headers (CF-179). No database required."""

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.main import create_app
from apps.api.settings import Settings
from tests.conftest import StubReadinessProbe

pytestmark = pytest.mark.security

EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "content-security-policy": "frame-ancestors 'none'",
    "referrer-policy": "no-referrer",
}


def _insecure_app() -> FastAPI:
    """A local-style app whose cookies are not Secure, therefore no HSTS."""
    return create_app(
        settings=Settings(
            environment="test",
            session_cookie_secure=False,
            _env_file=None,
        ),
        readiness_probe=StubReadinessProbe(),
    )


@pytest.mark.parametrize("path", ["/health/live", "/docs", "/missing"])
async def test_headers_are_set_on_api_html_and_error_responses(client, path: str) -> None:
    response = await client.get(path)

    for name, value in EXPECTED_HEADERS.items():
        assert response.headers[name] == value


async def test_hsts_is_sent_when_cookies_are_secure(client) -> None:
    response = await client.get("/health/live")

    assert response.headers["strict-transport-security"] == ("max-age=31536000; includeSubDomains")


async def test_hsts_is_absent_when_cookies_are_not_secure() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_insecure_app()),
        base_url="http://testserver",
    ) as client:
        response = await client.get("/health/live")

    for name, value in EXPECTED_HEADERS.items():
        assert response.headers[name] == value
    assert "strict-transport-security" not in response.headers
