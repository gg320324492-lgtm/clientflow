"""Environment-based API settings.

Values come from process environment variables, with an optional local ``.env``
file. Every default here is a fake local placeholder. Real WorkOS credentials
and the session signing secret must be injected through the environment.
"""

from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.identity.auth.provider import MOCK_PROVIDER_ENVIRONMENTS
from backend.shared.database.urls import DEFAULT_DATABASE_URL

DEFAULT_SESSION_SECRET = "local-development-only-secret"
PROTECTED_ENVIRONMENTS = frozenset({"staging", "production"})
HOST_COOKIE_PREFIX = "__Host-"


def _with_host_prefix(name: str, *, secure: bool) -> str:
    """Apply the ``__Host-`` prefix only where the browser can accept it.

    ``__Host-`` requires ``Secure``, ``Path=/`` and no ``Domain`` attribute.
    Callers already set the path and omit the domain, so the only precondition
    left is the secure flag: on plain HTTP the cookie would be rejected.
    """
    if not secure or name.startswith(HOST_COOKIE_PREFIX):
        return name
    return f"{HOST_COOKIE_PREFIX}{name}"


class Settings(BaseSettings):
    """Runtime configuration for the API process."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["local", "test", "ci", "staging", "production"] = "local"
    database_url: str = DEFAULT_DATABASE_URL

    # --- Data subject erasure (OD-29) --------------------------------------
    #: HMAC key for the suppression identifier left behind by a DSR erasure.
    #: Missing or shorter than 16 characters fails the erasure closed; there
    #: is deliberately no plaintext fallback.
    dsr_suppression_salt: SecretStr | None = None

    # --- Authentication provider -------------------------------------------
    auth_provider: Literal["workos", "mock"] = "mock"
    auth_success_redirect_url: str = "/auth/me"
    workos_client_id: str | None = None
    workos_api_key: SecretStr | None = None
    workos_authorization_endpoint: str = "https://api.workos.com/sso/authorize"
    workos_token_endpoint: str = "https://api.workos.com/sso/token"
    workos_redirect_uri: str = "http://localhost:8000/auth/callback"
    workos_timeout_seconds: float = 10.0

    # --- Application session -----------------------------------------------
    session_secret: SecretStr = SecretStr(DEFAULT_SESSION_SECRET)
    session_cookie_name: str = "cf_session"
    csrf_cookie_name: str = "cf_csrf"
    auth_state_cookie_name: str = "cf_auth_state"
    pkce_cookie_name: str = "cf_auth_verifier"
    session_absolute_ttl_seconds: int = 12 * 60 * 60
    session_idle_ttl_seconds: int = 30 * 60
    session_cookie_secure: bool = True
    session_cookie_samesite: Literal["lax", "strict"] = "lax"
    auth_state_ttl_seconds: int = 10 * 60

    # --- Shared rate limit store (CF-205) ----------------------------------
    # ``memory`` keeps the process-local fixed window (single instance/tests).
    # ``postgres`` stores counters in ``rate_limit_window`` so every API
    # replica shares one budget. ``rate_limit_fail_open`` decides what happens
    # when that store is unreachable: allow and log (default) or deny.
    rate_limit_store: Literal["memory", "postgres"] = "memory"
    rate_limit_fail_open: bool = True

    # --- Sign-in rate limiting (CF-180, F-04) ------------------------------
    # Fixed window per client IP and route. The store above selects whether
    # the budget is process-local or shared across replicas.
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_requests: int = 20
    auth_rate_limit_window_seconds: int = 60

    # --- Inbound webhooks (CF-021) -----------------------------------------
    webhook_max_payload_bytes: int = 64 * 1024
    webhook_timestamp_tolerance_seconds: int = 5 * 60
    webhook_replay_cache_ttl_seconds: int = 10 * 60
    webhook_rate_limit_requests: int = 60
    webhook_rate_limit_window_seconds: int = 60
    webhook_rate_limit_enabled: bool = True

    # --- Communication provider webhooks (CF-183, CF-181 M1) ----------------
    # Separate budget from lead intake: provider retries can legitimately burst
    # after an upstream incident, and the shared ``webhook_max_payload_bytes``
    # cap above applies to this ingress too. The limiter is keyed per provider
    # and client IP. Process-local, like the sign-in budget.
    communication_webhook_rate_limit_enabled: bool = True
    communication_webhook_rate_limit_requests: int = 240
    communication_webhook_rate_limit_window_seconds: int = 60

    #: Upper bound on an issued unsubscribe link lifetime (CF-183). Issuance
    #: rejects a longer expiry instead of silently shortening it.
    unsubscribe_token_max_ttl_seconds: int = 30 * 24 * 60 * 60

    # --- Webhook endpoint lifecycle (CF-105) -------------------------------
    # Encrypts generated HMAC signing secrets at rest. When omitted, a
    # domain-separated key is derived from ``session_secret`` (local/test only).
    webhook_secret_encryption_key: SecretStr | None = None
    webhook_secret_rotation_max_overlap_seconds: int = 24 * 60 * 60

    # --- GoHighLevel PIT connection storage (CF-032) -----------------------
    # Encrypts stored PIT credentials. When omitted, a purpose-separated key is
    # derived from ``session_secret`` (local/test only).
    highlevel_token_encryption_key: SecretStr | None = None
    highlevel_token_rotation_days: int = 90
    highlevel_token_overlap_days: int = 7

    # --- Read-only assistant (CF-080) --------------------------------------
    # The assistant is disabled until a provider adapter is wired in; this is
    # only the per-call deadline for planning/composing.
    assistant_timeout_seconds: float = 20.0

    # --- AI provider for lead extraction (CF-147) --------------------------
    # ``unconfigured`` means no extraction can run: the worker's extraction
    # handler fails permanently with ``ai_provider_not_configured`` instead of
    # inventing a result. ``mock`` is a deterministic, offline adapter for
    # local development, tests and CI; it is refused outside those environments
    # because a synthetic extraction must never stand in for a real one.
    ai_provider: Literal["unconfigured", "mock"] = "unconfigured"

    # --- Effective cookie names (CF-179) -----------------------------------
    # Authentication, CSRF checks, cookie helpers and tests must all read the
    # session through these properties: the ``__Host-`` prefix is applied once
    # here instead of being hardcoded at each call site.
    @property
    def effective_session_cookie_name(self) -> str:
        return _with_host_prefix(self.session_cookie_name, secure=self.session_cookie_secure)

    @property
    def effective_csrf_cookie_name(self) -> str:
        return _with_host_prefix(self.csrf_cookie_name, secure=self.session_cookie_secure)

    @model_validator(mode="after")
    def _validate_authentication(self) -> Self:
        if self.auth_provider == "mock" and self.environment not in MOCK_PROVIDER_ENVIRONMENTS:
            raise ValueError("AUTH_PROVIDER=mock is only allowed in local, test or ci")

        if self.ai_provider == "mock" and self.environment not in MOCK_PROVIDER_ENVIRONMENTS:
            raise ValueError(
                "AI_PROVIDER=mock is only allowed in local, test or ci; "
                "a synthetic extraction must never stand in for a real one"
            )

        if self.auth_provider == "workos":
            missing: list[str] = []
            if not self.workos_client_id:
                missing.append("WORKOS_CLIENT_ID")
            api_key = self.workos_api_key
            if api_key is None or not api_key.get_secret_value():
                missing.append("WORKOS_API_KEY")
            if missing:
                raise ValueError("WorkOS configuration is incomplete: " + ", ".join(missing))

        if (
            self.environment in PROTECTED_ENVIRONMENTS
            and self.session_secret.get_secret_value() == DEFAULT_SESSION_SECRET
        ):
            raise ValueError("SESSION_SECRET must be set outside local, test and ci")

        if self.environment in PROTECTED_ENVIRONMENTS and not self.session_cookie_secure:
            raise ValueError("SESSION_COOKIE_SECURE must be true in staging and production")

        if not self.session_cookie_secure:
            for cookie_name in (self.session_cookie_name, self.csrf_cookie_name):
                if cookie_name.startswith(HOST_COOKIE_PREFIX):
                    raise ValueError(
                        f"{cookie_name} requires SESSION_COOKIE_SECURE=true; "
                        "browsers reject __Host- cookies without Secure"
                    )

        if self.environment in PROTECTED_ENVIRONMENTS:
            redirect_uri = urlsplit(self.workos_redirect_uri)
            if redirect_uri.scheme != "https" or not redirect_uri.netloc:
                raise ValueError(
                    "WORKOS_REDIRECT_URI must be a non-empty absolute https URL "
                    "in staging and production"
                )

        if self.session_absolute_ttl_seconds <= 0 or self.session_idle_ttl_seconds <= 0:
            raise ValueError("session lifetimes must be positive")
        if self.session_idle_ttl_seconds > self.session_absolute_ttl_seconds:
            raise ValueError(
                "SESSION_IDLE_TTL_SECONDS must not exceed SESSION_ABSOLUTE_TTL_SECONDS"
            )
        if self.auth_state_ttl_seconds <= 0:
            raise ValueError("AUTH_STATE_TTL_SECONDS must be positive")
        if self.auth_rate_limit_requests <= 0:
            raise ValueError("AUTH_RATE_LIMIT_REQUESTS must be positive")
        if self.auth_rate_limit_window_seconds <= 0:
            raise ValueError("AUTH_RATE_LIMIT_WINDOW_SECONDS must be positive")

        if self.webhook_max_payload_bytes <= 0:
            raise ValueError("WEBHOOK_MAX_PAYLOAD_BYTES must be positive")
        if self.webhook_timestamp_tolerance_seconds <= 0:
            raise ValueError("WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS must be positive")
        if self.webhook_replay_cache_ttl_seconds <= 0:
            raise ValueError("WEBHOOK_REPLAY_CACHE_TTL_SECONDS must be positive")
        if self.webhook_rate_limit_requests <= 0:
            raise ValueError("WEBHOOK_RATE_LIMIT_REQUESTS must be positive")
        if self.webhook_rate_limit_window_seconds <= 0:
            raise ValueError("WEBHOOK_RATE_LIMIT_WINDOW_SECONDS must be positive")
        if self.communication_webhook_rate_limit_requests <= 0:
            raise ValueError("COMMUNICATION_WEBHOOK_RATE_LIMIT_REQUESTS must be positive")
        if self.communication_webhook_rate_limit_window_seconds <= 0:
            raise ValueError("COMMUNICATION_WEBHOOK_RATE_LIMIT_WINDOW_SECONDS must be positive")
        if self.unsubscribe_token_max_ttl_seconds <= 0:
            raise ValueError("UNSUBSCRIBE_TOKEN_MAX_TTL_SECONDS must be positive")

        encryption_key = self.webhook_secret_encryption_key
        if encryption_key is not None:
            value = encryption_key.get_secret_value()
            if len(value) < 32:
                raise ValueError("WEBHOOK_SECRET_ENCRYPTION_KEY must be at least 32 characters")
        elif self.environment in PROTECTED_ENVIRONMENTS:
            raise ValueError("WEBHOOK_SECRET_ENCRYPTION_KEY must be set outside local, test and ci")
        if self.webhook_secret_rotation_max_overlap_seconds < 0:
            raise ValueError("WEBHOOK_SECRET_ROTATION_MAX_OVERLAP_SECONDS must not be negative")

        highlevel_key = self.highlevel_token_encryption_key
        if highlevel_key is not None:
            value = highlevel_key.get_secret_value()
            if len(value) < 32:
                raise ValueError("HIGHLEVEL_TOKEN_ENCRYPTION_KEY must be at least 32 characters")
        elif self.environment in PROTECTED_ENVIRONMENTS:
            raise ValueError(
                "HIGHLEVEL_TOKEN_ENCRYPTION_KEY must be set outside local, test and ci"
            )
        if self.highlevel_token_rotation_days <= 0:
            raise ValueError("HIGHLEVEL_TOKEN_ROTATION_DAYS must be positive")
        if self.highlevel_token_overlap_days < 0:
            raise ValueError("HIGHLEVEL_TOKEN_OVERLAP_DAYS must not be negative")
        if self.highlevel_token_overlap_days > self.highlevel_token_rotation_days:
            raise ValueError("HIGHLEVEL_TOKEN_OVERLAP_DAYS must not exceed the rotation window")
        if self.assistant_timeout_seconds <= 0:
            raise ValueError("ASSISTANT_TIMEOUT_SECONDS must be positive")
        return self
