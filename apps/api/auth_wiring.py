"""Build the configured identity-provider adapter from API settings.

The mock adapter is development/test-only. This factory refuses it outside the
allowed environments even if settings were constructed another way.
"""

from apps.api.settings import Settings
from backend.identity.auth.contracts import IdentityProviderPort
from backend.identity.auth.provider import (
    MockIdentityProvider,
    WorkOSAuthKitAdapter,
    WorkOSAuthKitConfig,
    supports_mock_provider,
)


def build_identity_provider(settings: Settings) -> IdentityProviderPort:
    if settings.auth_provider == "mock":
        if not supports_mock_provider(settings.environment):
            raise RuntimeError("the mock identity provider is only available in local, test or ci")
        return MockIdentityProvider(callback_url=settings.workos_redirect_uri)

    client_id = settings.workos_client_id
    api_key = settings.workos_api_key
    if not client_id or api_key is None:
        raise RuntimeError("WorkOS credentials are required when AUTH_PROVIDER=workos")
    return WorkOSAuthKitAdapter(
        WorkOSAuthKitConfig(
            client_id=client_id,
            client_secret=api_key.get_secret_value(),
            authorization_endpoint=settings.workos_authorization_endpoint,
            token_endpoint=settings.workos_token_endpoint,
            timeout_seconds=settings.workos_timeout_seconds,
        )
    )
