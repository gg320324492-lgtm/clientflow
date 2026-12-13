"""Identity-provider adapters. No database or network required."""

from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from backend.identity.auth.contracts import (
    MAX_IDENTITY_DISPLAY_NAME_LENGTH,
    MAX_IDENTITY_EMAIL_LENGTH,
    MAX_IDENTITY_SUBJECT_LENGTH,
    IdentityClaimsError,
    ProviderIdentity,
)
from backend.identity.auth.provider import (
    DEFAULT_MOCK_EMAIL,
    DEFAULT_MOCK_SUBJECT,
    MockIdentityProvider,
    ProviderError,
    WorkOSAuthKitAdapter,
    WorkOSAuthKitConfig,
    identity_from_payload,
    supports_mock_provider,
)

CONFIG = WorkOSAuthKitConfig(
    client_id="client_test",
    client_secret="test-client-secret",
    authorization_endpoint="https://api.workos.test/sso/authorize",
    token_endpoint="https://api.workos.test/sso/token",
)


def test_authorization_url_carries_state_and_pkce() -> None:
    adapter = WorkOSAuthKitAdapter(CONFIG)

    url = adapter.authorization_url(
        state="signed-state",
        redirect_uri="https://api.test/auth/callback",
        code_challenge="challenge-value",
    )
    params = parse_qs(urlparse(url).query)

    assert url.startswith("https://api.workos.test/sso/authorize?")
    assert params["client_id"] == ["client_test"]
    assert params["redirect_uri"] == ["https://api.test/auth/callback"]
    assert params["response_type"] == ["code"]
    assert params["state"] == ["signed-state"]
    assert params["code_challenge"] == ["challenge-value"]
    assert params["code_challenge_method"] == ["S256"]


async def test_exchange_code_sends_form_and_parses_profile() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "profile": {
                    "id": "user_01",
                    "email": "ada@example.test",
                    "email_verified": True,
                    "first_name": "Ada",
                    "last_name": "Lovelace",
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = WorkOSAuthKitAdapter(CONFIG, client=client)
        identity = await adapter.exchange_code(
            code="auth-code",
            redirect_uri="https://api.test/auth/callback",
            code_verifier="verifier-value",
        )

    assert identity == ProviderIdentity(
        subject="user_01",
        email="ada@example.test",
        email_verified=True,
        display_name="Ada Lovelace",
    )
    assert len(seen) == 1
    assert seen[0].url == "https://api.workos.test/sso/token"
    body = seen[0].content.decode()
    assert "client_id=client_test" in body
    assert "grant_type=authorization_code" in body
    assert "code=auth-code" in body
    assert "code_verifier=verifier-value" in body


async def test_exchange_code_accepts_authkit_user_shape() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "user": {
                    "id": "user_02",
                    "email": "grace@example.test",
                    "email_verified": True,
                    "name": "Grace Hopper",
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = WorkOSAuthKitAdapter(CONFIG, client=client)
        identity = await adapter.exchange_code(
            code="code", redirect_uri="https://api.test/cb", code_verifier="verifier"
        )

    assert identity == ProviderIdentity(
        subject="user_02",
        email="grace@example.test",
        email_verified=True,
        display_name="Grace Hopper",
    )


async def test_provider_rejection_becomes_a_domain_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = WorkOSAuthKitAdapter(CONFIG, client=client)
        with pytest.raises(ProviderError):
            await adapter.exchange_code(
                code="bad", redirect_uri="https://api.test/cb", code_verifier="verifier"
            )


async def test_missing_claims_are_rejected() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"profile": {"id": "user_03"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = WorkOSAuthKitAdapter(CONFIG, client=client)
        with pytest.raises(ProviderError):
            await adapter.exchange_code(
                code="code", redirect_uri="https://api.test/cb", code_verifier="verifier"
            )


@pytest.mark.parametrize(
    "profile",
    [
        {"id": "user_04", "email": "unverified@example.test"},
        {"id": "user_04", "email": "unverified@example.test", "email_verified": False},
        {"id": "user_04", "email": "unverified@example.test", "email_verified": "true"},
        {"id": "user_04", "email": "unverified@example.test", "email_verified": 1},
        {"id": "user_04", "email": "unverified@example.test", "email_verified": None},
    ],
    ids=["missing", "false", "string", "integer", "null"],
)
def test_payload_without_boolean_true_email_verified_fails_closed(
    profile: dict[str, object],
) -> None:
    identity = identity_from_payload({"profile": profile})

    assert identity.email_verified is False


def test_payload_email_verified_true_is_preserved() -> None:
    identity = identity_from_payload(
        {"profile": {"id": "user_05", "email": "verified@example.test", "email_verified": True}}
    )

    assert identity.email_verified is True


async def test_mock_provider_returns_its_callback_and_identity() -> None:
    identity = ProviderIdentity(
        subject="mock|someone",
        email="someone@example.test",
        email_verified=True,
        display_name="Synthetic",
    )
    adapter = MockIdentityProvider(callback_url="https://api.test/auth/callback", identity=identity)

    url = adapter.authorization_url(
        state="state-value",
        redirect_uri="https://api.test/auth/callback",
        code_challenge="challenge",
    )
    params = parse_qs(urlparse(url).query)

    assert url.startswith("https://api.test/auth/callback?")
    assert params["state"] == ["state-value"]
    assert (
        await adapter.exchange_code(
            code=params["code"][0],
            redirect_uri="https://api.test/auth/callback",
            code_verifier="verifier",
        )
        == identity
    )


async def test_mock_provider_default_identity_is_email_verified() -> None:
    adapter = MockIdentityProvider(callback_url="https://api.test/auth/callback")

    identity = await adapter.exchange_code(
        code="mock-authorization-code",
        redirect_uri="https://api.test/auth/callback",
        code_verifier="verifier",
    )

    assert identity.subject == DEFAULT_MOCK_SUBJECT
    assert identity.email == DEFAULT_MOCK_EMAIL
    assert identity.email_verified is True


def test_mock_support_is_limited_to_development_environments() -> None:
    assert supports_mock_provider("local")
    assert supports_mock_provider("test")
    assert supports_mock_provider("ci")
    assert not supports_mock_provider("staging")
    assert not supports_mock_provider("production")


def _payload(**overrides: object) -> dict[str, object]:
    profile: dict[str, object] = {
        "id": "user_01",
        "email": "ada@example.test",
        "email_verified": True,
        "name": "Ada Lovelace",
    }
    profile.update(overrides)
    return {"profile": profile}


@pytest.mark.parametrize(
    "profile_overrides",
    [
        {"id": "s" * (MAX_IDENTITY_SUBJECT_LENGTH + 1)},
        {"email": "a" * MAX_IDENTITY_EMAIL_LENGTH + "@example.test"},
        {"name": "n" * (MAX_IDENTITY_DISPLAY_NAME_LENGTH + 1)},
    ],
    ids=["subject", "email", "display-name"],
)
def test_identity_from_payload_rejects_oversized_claims(
    profile_overrides: dict[str, object],
) -> None:
    with pytest.raises(IdentityClaimsError):
        identity_from_payload(_payload(**profile_overrides))


def test_identity_from_payload_accepts_claims_at_the_limit() -> None:
    identity = identity_from_payload(
        _payload(
            id="s" * MAX_IDENTITY_SUBJECT_LENGTH,
            email="a" * (MAX_IDENTITY_EMAIL_LENGTH - len("@example.test")) + "@example.test",
            name="n" * MAX_IDENTITY_DISPLAY_NAME_LENGTH,
        )
    )

    assert len(identity.subject) == MAX_IDENTITY_SUBJECT_LENGTH
    assert len(identity.email) == MAX_IDENTITY_EMAIL_LENGTH
    assert identity.display_name is not None
    assert len(identity.display_name) == MAX_IDENTITY_DISPLAY_NAME_LENGTH
