"""CRM 联系人映射表的数据库级约束（CF-033）。

使用一次性 schema 验证：

* 跨租户的联系人引用被复合外键拒绝；
* 跨租户的台账操作引用被复合外键拒绝；
* 同一联系人 / 同一外部记录的唯一约束生效。

不访问任何真实 CRM。
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.integrations.contacts.models  # noqa: F401  (registers crm_contact_record)
import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.workflows.operations.models  # noqa: F401  (registers external_operation)
from backend.integrations.contacts.models import CrmContactRecord
from backend.leads.contacts.models import Contact
from backend.workflows.operations.models import ExternalOperation, ExternalOperationState
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def create_contact(session: AsyncSession, tenant_id: UUID) -> UUID:
    contact = Contact(tenant_id=tenant_id, display_name="Synthetic Contact")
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
        request_fingerprint=fingerprint(uuid4().hex),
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
    external_contact_id: str,
) -> CrmContactRecord:
    return CrmContactRecord(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        provider="mock-crm",
        external_contact_id=external_contact_id,
        mapping_version="2026-12-07.1",
        last_operation_id=operation_id,
    )


async def test_cross_tenant_references_and_duplicates_are_rejected(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        contact_a = await create_contact(session, tenant_a.id)
        contact_b = await create_contact(session, tenant_b.id)
        operation_a = await create_operation(session, tenant_a.id)
        operation_b = await create_operation(session, tenant_b.id)
        await session.commit()

        # 跨租户联系人：tenant_a 的映射指向 tenant_b 的联系人。
        session.add(
            build_record(
                tenant_id=tenant_a.id,
                contact_id=contact_b,
                operation_id=operation_a,
                external_contact_id="mock-contact-cross-contact",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # 跨租户台账：tenant_a 的映射指向 tenant_b 的操作。
        session.add(
            build_record(
                tenant_id=tenant_a.id,
                contact_id=contact_a,
                operation_id=operation_b,
                external_contact_id="mock-contact-cross-operation",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # 合法映射。
        session.add(
            build_record(
                tenant_id=tenant_a.id,
                contact_id=contact_a,
                operation_id=operation_a,
                external_contact_id="mock-contact-0001",
            )
        )
        await session.commit()

        # 同一联系人重复映射。
        session.add(
            build_record(
                tenant_id=tenant_a.id,
                contact_id=contact_a,
                operation_id=operation_a,
                external_contact_id="mock-contact-0002",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # 同一外部记录被第二个联系人争用。
        contact_a2 = await create_contact(session, tenant_a.id)
        await session.commit()
        session.add(
            build_record(
                tenant_id=tenant_a.id,
                contact_id=contact_a2,
                operation_id=operation_a,
                external_contact_id="mock-contact-0001",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()
