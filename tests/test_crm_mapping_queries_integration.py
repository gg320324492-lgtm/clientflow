"""CRM 映射只读查询的数据库级租户隔离与分页（CF-109）。

使用一次性 schema 验证：

* 查询只返回当前租户的映射；
* 跨租户联系人与外部记录 ID 表现为「不存在」；
* 固定排序与 offset 分页可复现。

不访问任何真实 CRM，全部为合成数据。
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.integrations.contacts.models  # noqa: F401  (registers crm_contact_record)
import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.workflows.operations.models  # noqa: F401  (registers external_operation)
from backend.integrations.contacts.models import CrmContactRecord
from backend.integrations.contacts.queries import (
    ContactNotFoundError,
    CrmMappingNotFoundError,
    CrmMappingQueryService,
    SqlCrmMappingQueryRepository,
)
from backend.leads.contacts.models import Contact
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationState,
)
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def create_contact(session: AsyncSession, tenant_id: UUID, name: str) -> UUID:
    contact = Contact(tenant_id=tenant_id, display_name=name)
    session.add(contact)
    await session.flush()
    return contact.id


async def create_operation(session: AsyncSession, tenant_id: UUID) -> UUID:
    operation = ExternalOperation(
        id=uuid4(),
        tenant_id=tenant_id,
        provider="mock-crm",
        operation_type="contact_upsert",
        idempotency_key=f"key-{uuid4().hex}",
        request_fingerprint=hashlib.sha256(uuid4().hex.encode()).hexdigest(),
        state=ExternalOperationState.CONFIRMED,
        attempt_count=1,
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(operation)
    await session.flush()
    return operation.id


def build_record(
    *,
    tenant_id: UUID,
    contact_id: UUID,
    operation_id: UUID,
    provider: str,
    external_contact_id: str,
    created_at: datetime,
) -> CrmContactRecord:
    return CrmContactRecord(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        provider=provider,
        external_contact_id=external_contact_id,
        mapping_version="2026-12-07.1",
        last_operation_id=operation_id,
        created_at=created_at,
        updated_at=created_at,
    )


async def test_mapping_queries_are_tenant_scoped_and_paginated(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        contact_a = await create_contact(session, tenant_a.id, "Synthetic A")
        contact_b = await create_contact(session, tenant_b.id, "Synthetic B")
        operation_a = await create_operation(session, tenant_a.id)
        operation_b = await create_operation(session, tenant_b.id)
        session.add_all(
            [
                build_record(
                    tenant_id=tenant_a.id,
                    contact_id=contact_a,
                    operation_id=operation_a,
                    provider="alpha",
                    external_contact_id="ext-a1",
                    created_at=NOW,
                ),
                build_record(
                    tenant_id=tenant_a.id,
                    contact_id=contact_a,
                    operation_id=operation_a,
                    provider="beta",
                    external_contact_id="ext-a2",
                    created_at=NOW - timedelta(minutes=1),
                ),
                build_record(
                    tenant_id=tenant_b.id,
                    contact_id=contact_b,
                    operation_id=operation_b,
                    provider="alpha",
                    external_contact_id="ext-b1",
                    created_at=NOW,
                ),
            ]
        )
        await session.commit()

        service = CrmMappingQueryService(SqlCrmMappingQueryRepository(session))

        page = await service.list_for_contact(tenant_a.id, contact_a)
        assert page.total == 2
        assert [record.provider for record in page.items] == ["alpha", "beta"]

        paged = await service.list_for_contact(
            tenant_a.id,
            contact_a,
            limit=1,
            offset=1,
        )
        assert [record.provider for record in paged.items] == ["beta"]
        assert paged.total == 2
        assert paged.limit == 1
        assert paged.offset == 1

        all_a = await service.list_mappings(tenant_a.id)
        assert {record.external_contact_id for record in all_a.items} == {
            "ext-a1",
            "ext-a2",
        }

        filtered = await service.list_mappings(tenant_a.id, provider="alpha")
        assert [record.external_contact_id for record in filtered.items] == ["ext-a1"]

        found = await service.lookup_by_external_id(tenant_a.id, "alpha", "ext-a1")
        assert found.contact_id == contact_a
        assert found.last_operation_id == operation_a

        # 其他租户的外部记录：与不存在完全一致。
        with pytest.raises(CrmMappingNotFoundError):
            await service.lookup_by_external_id(tenant_a.id, "alpha", "ext-b1")

        # 其他租户的联系人：与不存在完全一致。
        with pytest.raises(ContactNotFoundError):
            await service.list_for_contact(tenant_a.id, contact_b)

        with pytest.raises(ContactNotFoundError):
            await service.list_for_contact(tenant_a.id, uuid4())

        # tenant_b 自己的查询仍然正常。
        found_b = await service.lookup_by_external_id(tenant_b.id, "alpha", "ext-b1")
        assert found_b.contact_id == contact_b
