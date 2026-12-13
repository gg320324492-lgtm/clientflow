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


def _staging_workos_settings(**overrides: object) -> Settings:
    """A valid staging WorkOS configuration; override one field per test."""
    values: dict[str, object] = {
        "environment": "staging",
        "session_secret": "staging-only-session-secret",
        "webhook_secret_encryption_key": "w" * 32,
        "highlevel_token_encryption_key": "h" * 32,
        "session_cookie_secure": True,
        "workos_redirect_uri": "https://pilot.example.com/auth/callback",
    }
    values.update(overrides)
    return _workos_settings(**values)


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


def test_staging_rejects_insecure_session_cookie() -> None:
    with pytest.raises(ValidationError, match="SESSION_COOKIE_SECURE"):
        _staging_workos_settings(session_cookie_secure=False)


def test_production_rejects_insecure_session_cookie() -> None:
    with pytest.raises(ValidationError, match="SESSION_COOKIE_SECURE"):
        _staging_workos_settings(environment="production", session_cookie_secure=False)


def test_staging_accepts_secure_session_cookie() -> None:
    settings = _staging_workos_settings(session_cookie_secure=True)

    assert settings.environment == "staging"
    assert settings.session_cookie_secure is True


def test_staging_rejects_empty_workos_redirect_uri() -> None:
    with pytest.raises(ValidationError, match="WORKOS_REDIRECT_URI"):
        _staging_workos_settings(workos_redirect_uri="")


def test_staging_rejects_plain_http_workos_redirect_uri() -> None:
    with pytest.raises(ValidationError, match="WORKOS_REDIRECT_URI"):
        _staging_workos_settings(workos_redirect_uri="http://pilot.example.com/auth/callback")


def test_production_rejects_plain_http_workos_redirect_uri() -> None:
    with pytest.raises(ValidationError, match="WORKOS_REDIRECT_URI"):
        _staging_workos_settings(
            environment="production",
            workos_redirect_uri="http://pilot.example.com/auth/callback",
        )


def test_staging_rejects_https_redirect_uri_without_a_host() -> None:
    with pytest.raises(ValidationError, match="WORKOS_REDIRECT_URI"):
        _staging_workos_settings(workos_redirect_uri="https://")


def test_staging_accepts_https_workos_redirect_uri() -> None:
    settings = _staging_workos_settings(
        workos_redirect_uri="https://pilot.example.com/auth/callback"
    )

    assert settings.workos_redirect_uri == "https://pilot.example.com/auth/callback"


def test_local_accepts_insecure_session_cookie_and_http_redirect() -> None:
    settings = Settings(
        environment="local",
        session_cookie_secure=False,
        workos_redirect_uri="http://localhost:8000/auth/callback",
        _env_file=None,
    )

    assert settings.session_cookie_secure is False
    assert settings.workos_redirect_uri == "http://localhost:8000/auth/callback"


def test_test_environment_accepts_insecure_session_cookie() -> None:
    settings = _workos_settings(session_cookie_secure=False)

    assert settings.environment == "test"
    assert settings.session_cookie_secure is False


def test_ci_environment_accepts_insecure_session_cookie() -> None:
    settings = Settings(environment="ci", session_cookie_secure=False, _env_file=None)

    assert settings.session_cookie_secure is False


def test_production_rejects_the_mock_ai_provider() -> None:
    with pytest.raises(ValidationError, match="AI_PROVIDER=mock"):
        _staging_workos_settings(environment="production", ai_provider="mock")


def test_staging_rejects_the_mock_ai_provider() -> None:
    with pytest.raises(ValidationError, match="AI_PROVIDER=mock"):
        _staging_workos_settings(ai_provider="mock")


def test_mock_ai_provider_is_allowed_in_test_environments() -> None:
    settings = Settings(environment="test", ai_provider="mock", _env_file=None)

    assert settings.ai_provider == "mock"


def test_ai_provider_defaults_to_unconfigured() -> None:
    settings = Settings(environment="test", _env_file=None)

    assert settings.ai_provider == "unconfigured"


def test_secure_cookies_use_the_host_prefix() -> None:
    settings = Settings(environment="test", session_cookie_secure=True, _env_file=None)

    assert settings.effective_session_cookie_name == "__Host-cf_session"
    assert settings.effective_csrf_cookie_name == "__Host-cf_csrf"


def test_insecure_cookies_keep_the_configured_names() -> None:
    settings = Settings(environment="test", session_cookie_secure=False, _env_file=None)

    assert settings.effective_session_cookie_name == "cf_session"
    assert settings.effective_csrf_cookie_name == "cf_csrf"


def test_configured_cookie_names_are_prefixed_once() -> None:
    settings = Settings(
        environment="test",
        session_cookie_secure=True,
        session_cookie_name="workspace_session",
        csrf_cookie_name="workspace_csrf",
        _env_file=None,
    )

    assert settings.effective_session_cookie_name == "__Host-workspace_session"
    assert settings.effective_csrf_cookie_name == "__Host-workspace_csrf"


def test_already_prefixed_cookie_names_are_not_prefixed_twice() -> None:
    settings = Settings(
        environment="test",
        session_cookie_secure=True,
        session_cookie_name="__Host-cf_session",
        _env_file=None,
    )

    assert settings.effective_session_cookie_name == "__Host-cf_session"


def test_host_prefixed_names_require_the_secure_flag() -> None:
    with pytest.raises(ValidationError, match="SESSION_COOKIE_SECURE"):
        Settings(
            environment="test",
            session_cookie_secure=False,
            session_cookie_name="__Host-cf_session",
            _env_file=None,
        )
