"""End-to-end authentication routes against PostgreSQL. Synthetic data only."""

from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.contracts import ProviderIdentity
from backend.identity.auth.models import AuthSession
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL, MockIdentityProvider
from backend.identity.models import User
from tests.conftest import TEST_CSRF_COOKIE_NAME, TEST_SESSION_COOKIE_NAME, StubReadinessProbe

pytestmark = pytest.mark.integration

REDIRECT_URI = "https://api.test/auth/callback"


@pytest.fixture
def auth_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    return create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _complete_login(client: AsyncClient) -> str:
    """Run login and callback, returning the raw CSRF token for later use."""
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    csrf = client.cookies.get(TEST_CSRF_COOKIE_NAME)
    assert csrf
    return csrf


async def test_login_callback_and_me(auth_app: FastAPI) -> None:
    async with _client(auth_app) as client:
        csrf = await _complete_login(client)

        me = await client.get("/auth/me")

        assert me.status_code == 200
        body = me.json()
        assert body["user"]["email"] == DEFAULT_MOCK_EMAIL
        assert body["user"]["display_name"] == "Synthetic Owner"
        assert "expires_at" in body["session"]
        assert "idle_expires_at" in body["session"]
        assert "tenant" not in me.text.lower()
        assert csrf


async def test_session_and_csrf_cookies_are_scoped_correctly(auth_app: FastAPI) -> None:
    async with _client(auth_app) as client:
        login = await client.get("/auth/login")
        state_cookies = login.headers.get_list("set-cookie")
        state_cookie = next(value for value in state_cookies if value.startswith("cf_auth_state="))
        assert "httponly" in state_cookie.lower()
        assert "secure" in state_cookie.lower()

        callback = await client.get(login.headers["location"])

        cookies = callback.headers.get_list("set-cookie")
        session_cookie = next(
            value for value in cookies if value.startswith(f"{TEST_SESSION_COOKIE_NAME}=")
        )
        csrf_cookie = next(
            value for value in cookies if value.startswith(f"{TEST_CSRF_COOKIE_NAME}=")
        )

        # CF-179: secure deployments use the __Host- prefix, which browsers
        # only accept with Secure, Path=/ and no Domain attribute.
        assert TEST_SESSION_COOKIE_NAME == "__Host-cf_session"
        assert TEST_CSRF_COOKIE_NAME == "__Host-cf_csrf"
        assert "domain=" not in session_cookie.lower()
        assert "domain=" not in csrf_cookie.lower()
        assert "path=/" in session_cookie.lower()
        assert "path=/" in csrf_cookie.lower()

        assert "httponly" in session_cookie.lower()
        assert "secure" in session_cookie.lower()
        assert "samesite=lax" in session_cookie.lower()
        assert "httponly" not in csrf_cookie.lower()
        assert "secure" in csrf_cookie.lower()
        assert "samesite=lax" in csrf_cookie.lower()


async def test_me_requires_a_session(auth_app: FastAPI) -> None:
    async with _client(auth_app) as client:
        response = await client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "authentication_required"


async def test_logout_requires_csrf_and_revokes_the_session(auth_app: FastAPI) -> None:
    async with _client(auth_app) as client:
        csrf = await _complete_login(client)
        session_token = client.cookies.get(TEST_SESSION_COOKIE_NAME)
        assert session_token

        missing = await client.post("/auth/logout")
        assert missing.status_code == 403
        assert missing.json()["code"] == "csrf_failed"

        wrong = await client.post("/auth/logout", headers={"X-CSRF-Token": "wrong-token"})
        assert wrong.status_code == 403

        logged_out = await client.post("/auth/logout", headers={"X-CSRF-Token": csrf})
        assert logged_out.status_code == 204

        after = await client.get("/auth/me")
        assert after.status_code == 401

    async with _client(auth_app) as replay:
        replayed = await replay.get(
            "/auth/me", headers={"Cookie": f"{TEST_SESSION_COOKIE_NAME}={session_token}"}
        )
        assert replayed.status_code == 401


async def test_tampered_state_is_rejected(auth_app: FastAPI) -> None:
    async with _client(auth_app) as client:
        login = await client.get("/auth/login")
        parsed = urlparse(login.headers["location"])
        params = parse_qs(parsed.query)
        params["state"] = ["tampered-state"]
        tampered = parsed._replace(query=urlencode(params, doseq=True)).geturl()

        response = await client.get(tampered)

    assert response.status_code == 400
    assert response.json()["code"] == "auth_state_invalid"


async def test_callback_without_state_cookie_is_rejected(auth_app: FastAPI) -> None:
    async with _client(auth_app) as client:
        response = await client.get(
            "/auth/callback", params={"code": "mock-authorization-code", "state": "anything"}
        )

    assert response.status_code == 400
    assert response.json()["code"] == "auth_state_invalid"


async def test_unverified_provider_email_is_rejected_without_creating_a_user(
    auth_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    auth_app.state.identity_provider = MockIdentityProvider(
        callback_url=REDIRECT_URI,
        identity=ProviderIdentity(
            subject="mock|unverified-new-user",
            email="unverified-route@example.test",
            email_verified=False,
            display_name="Unverified",
        ),
    )

    async with _client(auth_app) as client:
        login = await client.get("/auth/login")
        assert login.status_code == 303
        response = await client.get(login.headers["location"])

    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "email_not_verified"
    assert client.cookies.get(TEST_SESSION_COOKIE_NAME) is None

    async with auth_session_factory() as session:
        assert (await session.scalars(select(User))).all() == []
        assert (await session.scalars(select(AuthSession))).all() == []
