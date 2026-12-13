"""Provider-neutral identity adapters and the development-only mock.

WorkOS AuthKit is the approved first provider (ADR-104). The port keeps vendor
payloads out of the domain, so a different OIDC provider can be added without
changing services or routes.
"""

from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from backend.identity.auth.contracts import (
    MAX_IDENTITY_DISPLAY_NAME_LENGTH,
    MAX_IDENTITY_EMAIL_LENGTH,
    MAX_IDENTITY_SUBJECT_LENGTH,
    IdentityClaimsError,
    ProviderIdentity,
)

MOCK_PROVIDER_ENVIRONMENTS = frozenset({"local", "test", "ci"})
DEFAULT_MOCK_SUBJECT = "mock|synthetic-owner"
DEFAULT_MOCK_EMAIL = "owner@example.test"
DEFAULT_MOCK_DISPLAY_NAME = "Synthetic Owner"


class ProviderError(RuntimeError):
    """The identity provider rejected the exchange or returned invalid data."""


@dataclass(frozen=True, slots=True)
class WorkOSAuthKitConfig:
    """WorkOS AuthKit endpoints and client credentials.

    ``client_secret`` must come from the environment; it is never logged and
    never returned to a client.
    """

    client_id: str
    client_secret: str
    authorization_endpoint: str
    token_endpoint: str
    timeout_seconds: float = 10.0


class WorkOSAuthKitAdapter:
    """OIDC authorization-code flow against WorkOS AuthKit."""

    def __init__(
        self,
        config: WorkOSAuthKitConfig,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._client = client

    def authorization_url(self, *, state: str, redirect_uri: str, code_challenge: str) -> str:
        params = {
            "client_id": self._config.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self._config.authorization_endpoint}?{urlencode(params)}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str
    ) -> ProviderIdentity:
        form = {
            "client_id": self._config.client_id,
            "client_secret": self._config.client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
        headers = {"Accept": "application/json"}
        try:
            if self._client is None:
                async with httpx.AsyncClient(timeout=self._config.timeout_seconds) as client:
                    response = await client.post(
                        self._config.token_endpoint, data=form, headers=headers
                    )
            else:
                response = await self._client.post(
                    self._config.token_endpoint, data=form, headers=headers
                )
        except httpx.HTTPError as exc:
            raise ProviderError("identity provider request failed") from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"identity provider rejected the code exchange (HTTP {response.status_code})"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("identity provider returned invalid JSON") from exc
        return identity_from_payload(payload)


def identity_from_payload(payload: object) -> ProviderIdentity:
    """Extract the port identity from a WorkOS token response.

    WorkOS has returned the person under ``profile`` and, for AuthKit, under
    ``user``. Accept both shapes and never pass the raw payload to callers.
    """
    if not isinstance(payload, dict):
        raise ProviderError("identity provider payload is not an object")
    profile = payload.get("profile") or payload.get("user") or payload.get("data")
    if not isinstance(profile, dict):
        raise ProviderError("identity provider payload has no profile")

    subject = profile.get("id") or profile.get("user_id") or profile.get("sub")
    email = profile.get("email")
    if not isinstance(subject, str) or not subject:
        raise ProviderError("identity provider profile has no subject")
    if not isinstance(email, str) or not email:
        raise ProviderError("identity provider profile has no email")

    # CF-176: only the literal boolean ``true`` counts as verified. A missing,
    # stringly-typed or otherwise ambiguous claim fails closed so an unverified
    # identity can never bind a user provisioned by email.
    email_verified = profile.get("email_verified") is True

    display_name = profile.get("name")
    if not isinstance(display_name, str) or not display_name:
        first = profile.get("first_name")
        last = profile.get("last_name")
        parts = [part for part in (first, last) if isinstance(part, str) and part]
        display_name = " ".join(parts) or None

    # CF-180 (F-06): bound every claim to its database column before the
    # identity leaves the adapter. Fail with a domain error (mapped to a 4xx)
    # rather than letting the INSERT raise a constraint violation.
    if len(subject) > MAX_IDENTITY_SUBJECT_LENGTH:
        raise IdentityClaimsError("identity provider subject exceeds the maximum length")
    if len(email) > MAX_IDENTITY_EMAIL_LENGTH:
        raise IdentityClaimsError("identity provider email exceeds the maximum length")
    if display_name is not None and len(display_name) > MAX_IDENTITY_DISPLAY_NAME_LENGTH:
        raise IdentityClaimsError("identity provider display name exceeds the maximum length")

    return ProviderIdentity(
        subject=subject,
        email=email,
        email_verified=email_verified,
        display_name=display_name,
    )


class MockIdentityProvider:
    """Deterministic provider for local development and tests only.

    The API factory refuses to construct this adapter outside
    ``local``/``test``/``ci``, and settings reject it in staging/production.
    """

    def __init__(
        self,
        *,
        callback_url: str,
        identity: ProviderIdentity | None = None,
        code: str = "mock-authorization-code",
    ) -> None:
        self._callback_url = callback_url
        self._identity = identity or ProviderIdentity(
            subject=DEFAULT_MOCK_SUBJECT,
            email=DEFAULT_MOCK_EMAIL,
            email_verified=True,
            display_name=DEFAULT_MOCK_DISPLAY_NAME,
        )
        self._code = code

    def authorization_url(self, *, state: str, redirect_uri: str, code_challenge: str) -> str:
        # The mock skips the provider and returns straight to the callback.
        del redirect_uri, code_challenge
        params = {"code": self._code, "state": state}
        return f"{self._callback_url}?{urlencode(params)}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str
    ) -> ProviderIdentity:
        del redirect_uri, code_verifier
        if code != self._code:
            raise ProviderError("unknown mock authorization code")
        return self._identity


def supports_mock_provider(environment: str) -> bool:
    """Whether development-only authentication may run in this environment."""
    return environment in MOCK_PROVIDER_ENVIRONMENTS
