"""CF-184: a deployment may map each provider to exactly one tenant.

The resolver API resolves a delivery from the provider name alone, so a
shared deployment with two tenants under one provider would route events by
dict order and could write suppression into the wrong tenant. These tests
prove the guard fails at construction time.
"""

from __future__ import annotations

from uuid import UUID

import pytest

from backend.communication.webhooks import (
    ProviderWebhookConfig,
    StaticWebhookConfigResolver,
    WebhookConfigError,
    validate_single_tenant_per_provider,
)

TENANT_A = UUID("11111111-1111-4111-8111-111111111111")
TENANT_B = UUID("22222222-2222-4222-8222-222222222222")


def _config(tenant_id: UUID, *, provider: str = "sparkpost") -> ProviderWebhookConfig:
    return ProviderWebhookConfig(
        provider=provider,
        tenant_id=tenant_id,
        secret="synthetic-webhook-secret",
    )


def test_validator_accepts_one_tenant_per_provider() -> None:
    validate_single_tenant_per_provider(
        [
            _config(TENANT_A, provider="sparkpost"),
            _config(TENANT_A, provider="mailgun"),
        ]
    )


def test_validator_accepts_repeated_config_for_the_same_tenant() -> None:
    validate_single_tenant_per_provider([_config(TENANT_A), _config(TENANT_A)])


def test_validator_rejects_two_tenants_for_one_provider() -> None:
    with pytest.raises(WebhookConfigError):
        validate_single_tenant_per_provider([_config(TENANT_A), _config(TENANT_B)])


def test_resolver_construction_fails_for_two_tenants_of_one_provider() -> None:
    with pytest.raises(WebhookConfigError):
        StaticWebhookConfigResolver(
            {
                "account-a": _config(TENANT_A),
                "account-b": _config(TENANT_B),
            }
        )


def test_resolver_construction_accepts_single_tenant_deployments() -> None:
    resolver = StaticWebhookConfigResolver(
        {
            "sparkpost": _config(TENANT_A),
            "mailgun": _config(TENANT_A, provider="mailgun"),
        }
    )

    assert resolver.resolve("sparkpost") == _config(TENANT_A)
    assert resolver.resolve("sendgrid") is None
