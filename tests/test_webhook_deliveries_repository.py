"""数据库级测试：Webhook 投递记录的只读查询（CF-154）。

路由契约测试使用 Fake 仓库；这里直接驱动真实 SQLAlchemy 仓库，覆盖被 Fake
掩盖的回归：没有任何投递的新端点仍然是「存在的端点」，应返回空页而不是 404。
同时验证租户隔离、倒序以及只投影运维字段。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.deliveries import SqlWebhookDeliveryRepository
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _tenant(tenants: TenantDataFactory) -> SyntheticTenant:
    user = await tenants.create_user()
    tenant = await tenants.create_tenant()
    await tenants.create_membership(tenant=tenant, user=user)
    return tenant


def _endpoint(tenant_id: UUID) -> WebhookEndpoint:
    return WebhookEndpoint(
        id=uuid4(),
        tenant_id=tenant_id,
        source="website_form",
        endpoint_key=f"whk_{uuid4().hex[:12]}",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        idempotency_mode=WebhookIdempotencyMode.HEADER,
        source_event_id_path=None,
        status=WebhookEndpointStatus.ACTIVE,
        token_hash="0" * 64,
        created_at=datetime.now(UTC),
    )


def _delivery(
    tenant_id: UUID,
    endpoint_id: UUID,
    *,
    received_at: datetime,
    source_event_id: str,
) -> LeadSourceEvent:
    return LeadSourceEvent(
        id=uuid4(),
        tenant_id=tenant_id,
        endpoint_id=endpoint_id,
        source="website_form",
        source_event_id=source_event_id,
        identity_mode="header",
        idempotency_key=f"identity-{uuid4().hex}",
        payload_hash="a" * 64,
        processing_state=SourceEventProcessingState.PROCESSED,
        received_at=received_at,
    )


async def test_endpoint_without_deliveries_is_known_and_empty(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await _tenant(tenants)
    async with auth_session_factory() as session:
        endpoint = _endpoint(tenant.id)
        session.add(endpoint)
        await session.commit()

        repository = SqlWebhookDeliveryRepository(session)
        assert await repository.endpoint_exists(tenant.id, endpoint.id) is True
        items, total = await repository.fetch_page(
            tenant.id,
            endpoint.id,
            processing_state=None,
            lead_id=None,
            limit=25,
            offset=0,
        )
        assert list(items) == []
        assert total == 0


async def test_endpoint_existence_is_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    owner = await _tenant(tenants)
    other = await _tenant(tenants)
    async with auth_session_factory() as session:
        endpoint = _endpoint(owner.id)
        session.add(endpoint)
        await session.commit()

        repository = SqlWebhookDeliveryRepository(session)
        assert await repository.endpoint_exists(owner.id, endpoint.id) is True
        assert await repository.endpoint_exists(other.id, endpoint.id) is False


async def test_page_is_newest_first_and_projects_only_operational_fields(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await _tenant(tenants)
    newer_at = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
    older_at = newer_at - timedelta(minutes=5)
    async with auth_session_factory() as session:
        endpoint = _endpoint(tenant.id)
        session.add(endpoint)
        await session.flush()
        older = _delivery(
            tenant.id,
            endpoint.id,
            received_at=older_at,
            source_event_id="evt-older",
        )
        newer = _delivery(
            tenant.id,
            endpoint.id,
            received_at=newer_at,
            source_event_id="evt-newer",
        )
        session.add_all([older, newer])
        await session.commit()

        repository = SqlWebhookDeliveryRepository(session)
        items, total = await repository.fetch_page(
            tenant.id,
            endpoint.id,
            processing_state=None,
            lead_id=None,
            limit=25,
            offset=0,
        )
        assert total == 2
        assert [item.id for item in items] == [newer.id, older.id]
        assert items[0].source_event_id == "evt-newer"
        assert items[0].processing_state is SourceEventProcessingState.PROCESSED
        assert items[0].payload_hash == "a" * 64
