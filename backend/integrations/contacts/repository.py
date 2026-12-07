"""CRM 外部联系人映射的持久化边界（CF-033）。

所有查询都带 ``tenant_id``；跨租户 id 与不存在的 id 表现一致。
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.integrations.contacts.models import CrmContactRecord


class CrmContactRecordRepository(Protocol):
    """联系人 upsert 需要的映射表操作。"""

    async def get_by_contact(
        self,
        tenant_id: UUID,
        provider: str,
        contact_id: UUID,
        *,
        for_update: bool = False,
    ) -> CrmContactRecord | None:
        """按联系人与 provider 读取已有外部记录。"""
        ...

    async def get_by_external_id(
        self,
        tenant_id: UUID,
        provider: str,
        external_contact_id: str,
    ) -> CrmContactRecord | None:
        """按外部记录 ID 反查联系人。"""
        ...

    async def add(self, record: CrmContactRecord) -> None:
        """暂存一条新映射。"""
        ...

    async def commit(self) -> None:
        """提交当前事务。"""
        ...

    async def rollback(self) -> None:
        """回滚当前事务。"""
        ...


class SqlCrmContactRecordRepository:
    """SQLAlchemy 实现；与台账共享同一个 session 以便统一提交。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_contact(
        self,
        tenant_id: UUID,
        provider: str,
        contact_id: UUID,
        *,
        for_update: bool = False,
    ) -> CrmContactRecord | None:
        statement = select(CrmContactRecord).where(
            CrmContactRecord.tenant_id == tenant_id,
            CrmContactRecord.provider == provider,
            CrmContactRecord.contact_id == contact_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_by_external_id(
        self,
        tenant_id: UUID,
        provider: str,
        external_contact_id: str,
    ) -> CrmContactRecord | None:
        statement = select(CrmContactRecord).where(
            CrmContactRecord.tenant_id == tenant_id,
            CrmContactRecord.provider == provider,
            CrmContactRecord.external_contact_id == external_contact_id,
        )
        return await self._session.scalar(statement)

    async def add(self, record: CrmContactRecord) -> None:
        self._session.add(record)

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
