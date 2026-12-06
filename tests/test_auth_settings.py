"""Authentication settings and provider wiring. No database required."""

import pytest
from pydantic import ValidationError

from apps.api.auth_wiring import build_identity_provider
from apps.api.settings import DEFAULT_SESSION_SECRET, Settings
from backend.identity.auth.provider import (
    MockIdentityProvider,
    WorkOSAuthKitAdapter,
    supports_mock_provider,
)


def _workos_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "auth_provider": "workos",
        "workos_client_id": "client_test",
        "workos_api_key": "fake-workos-api-key",
        "workos_redirect_uri": "https://api.test/auth/callback",
        "session_secret": "test-only-session-secret",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_production_rejects_the_mock_provider() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            auth_provider="mock",
            session_secret="strong-production-secret",
            _env_file=None,
        )


def test_staging_rejects_the_mock_provider() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="staging",
            auth_provider="mock",
            session_secret="strong-staging-secret",
            _env_file=None,
        )


def test_workos_requires_credentials() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="test",
            auth_provider="workos",
            session_secret="test-only-session-secret",
            _env_file=None,
        )


def test_protected_environment_requires_a_non_default_session_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            auth_provider="workos",
            workos_client_id="client_test",
            workos_api_key="fake-workos-api-key",
            session_secret=DEFAULT_SESSION_SECRET,
            _env_file=None,
        )


def test_session_cookie_defaults_are_secure_and_lax() -> None:
    settings = Settings(environment="test", _env_file=None)

    assert settings.session_cookie_secure is True
    assert settings.session_cookie_samesite == "lax"
    assert settings.session_idle_ttl_seconds <= settings.session_absolute_ttl_seconds


def test_idle_ttl_cannot_exceed_absolute_ttl() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="test",
            session_absolute_ttl_seconds=60,
            session_idle_ttl_seconds=120,
            _env_file=None,
        )


def test_mock_provider_is_wired_only_for_development_environments() -> None:
    settings = Settings(environment="test", auth_provider="mock", _env_file=None)

    provider = build_identity_provider(settings)

    assert isinstance(provider, MockIdentityProvider)
    assert supports_mock_provider("test")
    assert not supports_mock_provider("production")


def test_workos_provider_is_wired_from_settings() -> None:
    provider = build_identity_provider(_workos_settings())

    assert isinstance(provider, WorkOSAuthKitAdapter)
