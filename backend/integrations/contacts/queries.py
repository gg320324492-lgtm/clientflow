"""CRM 外部记录映射的只读查询边界（CF-109）。

写路径仍然只有 :class:`~backend.integrations.contacts.service.ContactUpsertService`；
本模块只做 SELECT，并始终按服务端派生的 ``tenant_id`` 过滤。排序固定为
``provider ASC, created_at DESC, id ASC``：同一联系人在同一 provider 下至多
一条记录，``provider`` 已经是实际上的第一排序键，``id`` 作为最终决胜键保证
分页结果可复现。

跨租户与不存在的对象表现一致：查询不到即视为不存在，不区分两者。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.integrations.contacts.models import CrmContactRecord
from backend.leads.contacts.models import Contact

MAPPING_SORT = "provider_asc,created_at_desc,id_asc"
MAX_PAGE_SIZE = 200


class CrmMappingQueryError(Exception):
    """只读映射查询的可预期失败基类。"""

    status_code: int = 400
    code: str = "crm_mapping_query_error"
    default_detail: str = "The CRM mapping query could not be completed."

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail or self.default_detail)


class ContactNotFoundError(CrmMappingQueryError):
    """联系人不存在，或属于其他租户。"""

    status_code = 404
    code = "contact_not_found"
    default_detail = "The contact was not found."


class CrmMappingNotFoundError(CrmMappingQueryError):
    """外部记录映射不存在，或属于其他租户。"""

    status_code = 404
    code = "mapping_not_found"
    default_detail = "The CRM mapping was not found."


@dataclass(frozen=True, slots=True)
class CrmMappingPage:
    """一页映射查询结果。"""

    items: tuple[CrmContactRecord, ...]
    total: int
    limit: int
    offset: int


def _mapping_predicates(
    tenant_id: UUID,
    *,
    contact_id: UUID | None = None,
    provider: str | None = None,
) -> list[ColumnElement[bool]]:
    """构造统一的租户过滤条件；调用方无法绕过 ``tenant_id``。"""
    predicates: list[ColumnElement[bool]] = [CrmContactRecord.tenant_id == tenant_id]
    if contact_id is not None:
        predicates.append(CrmContactRecord.contact_id == contact_id)
    if provider is not None:
        predicates.append(CrmContactRecord.provider == provider)
    return predicates


class CrmMappingQueryRepository(Protocol):
    """只读查询所需的持久化操作。"""

    async def contact_exists(self, tenant_id: UUID, contact_id: UUID) -> bool:
        """联系人是否存在于该租户。"""
        ...

    async def count_mappings(
        self,
        tenant_id: UUID,
        *,
        contact_id: UUID | None = None,
        provider: str | None = None,
    ) -> int:
        """统计符合条件的映射数量。"""
        ...

    async def list_mappings(
        self,
        tenant_id: UUID,
        *,
        contact_id: UUID | None = None,
        provider: str | None = None,
        limit: int,
        offset: int,
    ) -> tuple[CrmContactRecord, ...]:
        """按固定排序读取一页映射。"""
        ...

    async def get_by_external_id(
        self,
        tenant_id: UUID,
        provider: str,
        external_contact_id: str,
    ) -> CrmContactRecord | None:
        """按外部记录 ID 反查唯一映射。"""
        ...


class SqlCrmMappingQueryRepository:
    """SQLAlchemy 只读实现。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def contact_exists(self, tenant_id: UUID, contact_id: UUID) -> bool:
        statement = select(Contact.id).where(
            Contact.tenant_id == tenant_id,
            Contact.id == contact_id,
            Contact.deleted_at.is_(None),
        )
        return await self._session.scalar(statement) is not None

    async def count_mappings(
        self,
        tenant_id: UUID,
        *,
        contact_id: UUID | None = None,
        provider: str | None = None,
    ) -> int:
        statement = select(func.count(CrmContactRecord.id)).where(
            *_mapping_predicates(
                tenant_id,
                contact_id=contact_id,
                provider=provider,
            )
        )
        return await self._session.scalar(statement) or 0

    async def list_mappings(
        self,
        tenant_id: UUID,
        *,
        contact_id: UUID | None = None,
        provider: str | None = None,
        limit: int,
        offset: int,
    ) -> tuple[CrmContactRecord, ...]:
        statement = (
            select(CrmContactRecord)
            .where(
                *_mapping_predicates(
                    tenant_id,
                    contact_id=contact_id,
                    provider=provider,
                )
            )
            .order_by(
                CrmContactRecord.provider.asc(),
                CrmContactRecord.created_at.desc(),
                CrmContactRecord.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        return tuple(await self._session.scalars(statement))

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


class CrmMappingQueryService:
    """映射查询的用例层；所有入口都要求显式租户 ID。"""

    def __init__(self, repository: CrmMappingQueryRepository) -> None:
        self._repository = repository

    async def list_for_contact(
        self,
        tenant_id: UUID,
        contact_id: UUID,
        *,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> CrmMappingPage:
        """列出某个联系人的外部记录映射；联系人不属于本租户时抛 404。"""
        if not await self._repository.contact_exists(tenant_id, contact_id):
            raise ContactNotFoundError()
        return await self._page(
            tenant_id,
            contact_id=contact_id,
            provider=provider,
            limit=limit,
            offset=offset,
        )

    async def list_mappings(
        self,
        tenant_id: UUID,
        *,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> CrmMappingPage:
        """按可选 provider 过滤列出租户内的映射。"""
        return await self._page(
            tenant_id,
            provider=provider,
            limit=limit,
            offset=offset,
        )

    async def lookup_by_external_id(
        self,
        tenant_id: UUID,
        provider: str,
        external_contact_id: str,
    ) -> CrmContactRecord:
        """按外部记录 ID 反查联系人映射；不存在时抛 404。"""
        record = await self._repository.get_by_external_id(
            tenant_id,
            provider,
            external_contact_id,
        )
        if record is None:
            raise CrmMappingNotFoundError()
        return record

    async def _page(
        self,
        tenant_id: UUID,
        *,
        contact_id: UUID | None = None,
        provider: str | None = None,
        limit: int,
        offset: int,
    ) -> CrmMappingPage:
        total = await self._repository.count_mappings(
            tenant_id,
            contact_id=contact_id,
            provider=provider,
        )
        items = await self._repository.list_mappings(
            tenant_id,
            contact_id=contact_id,
            provider=provider,
            limit=limit,
            offset=offset,
        )
        return CrmMappingPage(items=items, total=total, limit=limit, offset=offset)
