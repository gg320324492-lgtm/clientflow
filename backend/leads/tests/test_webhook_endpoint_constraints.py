"""Live-PostgreSQL constraints for webhook endpoint configuration (CF-021).

Synthetic data only. Tests skip when the Compose database is unreachable, like
the rest of the lead schema suite.
"""

from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import Tenant
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.leads.intake.repository import SqlWebhookEndpointRepository
from backend.leads.tests.conftest import TenantFixture
from backend.shared.security.webhooks import hash_bearer_token

pytestmark = pytest.mark.integration


def _bearer_endpoint(tenant_id: object, endpoint_key: str | None = None) -> WebhookEndpoint:
    return WebhookEndpoint(
        tenant_id=tenant_id,
        source="website_form",
        endpoint_key=endpoint_key or f"wh_{uuid4().hex}",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token("synthetic-token"),
        idempotency_mode=WebhookIdempotencyMode.HEADER,
        status=WebhookEndpointStatus.ACTIVE,
    )


async def test_active_endpoint_is_resolvable_and_revoked_is_not(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    active = _bearer_endpoint(tenant.tenant_id)
    revoked = _bearer_endpoint(tenant.tenant_id)
    revoked.status = WebhookEndpointStatus.REVOKED
    session.add_all([active, revoked])
    await session.commit()

    repository = SqlWebhookEndpointRepository(session)
    found = await repository.find_active(active.endpoint_key)

    assert found is not None
    assert found.tenant_id == tenant.tenant_id
    assert await repository.find_active(revoked.endpoint_key) is None


async def test_endpoint_key_is_globally_unique(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    key = f"wh_{uuid4().hex}"
    session.add(_bearer_endpoint(tenant.tenant_id, key))
    await session.commit()

    session.add(_bearer_endpoint(tenant.tenant_id, key))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_auth_mode_requires_matching_credential_column(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    session.add(
        WebhookEndpoint(
            tenant_id=tenant.tenant_id,
            source="website_form",
            endpoint_key=f"wh_{uuid4().hex}",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_payload_field_identity_requires_a_path(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    session.add(
        WebhookEndpoint(
            tenant_id=tenant.tenant_id,
            source="website_form",
            endpoint_key=f"wh_{uuid4().hex}",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            token_hash=hash_bearer_token("synthetic-token"),
            idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_deleting_tenant_removes_its_endpoints(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, other = tenants
    endpoint = _bearer_endpoint(tenant.tenant_id)
    other_endpoint = _bearer_endpoint(other.tenant_id)
    session.add_all([endpoint, other_endpoint])
    await session.commit()

    await session.execute(delete(Tenant).where(Tenant.id == tenant.tenant_id))
    await session.commit()

    remaining = set((await session.scalars(select(WebhookEndpoint))).all())
    assert endpoint not in remaining
    assert other_endpoint in remaining
