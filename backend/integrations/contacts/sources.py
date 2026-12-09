"""从租户数据库读取待同步的联系人快照（CF-033）。

只读取 ``contact`` 与 ``contact_identifier``，不读取任何 CRM 凭据或外部
payload。读取路径强制带 ``tenant_id``。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)


@dataclass(frozen=True, slots=True)
class ContactSourceSnapshot:
    """一个联系人用于映射的字段快照。"""

    contact_id: UUID
    display_name: str
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    source: str | None = None
    custom_fields: Mapping[str, str] = field(default_factory=dict)


class ContactSourceRepository(Protocol):
    """按租户读取联系人快照。"""

    async def get(
        self,
        tenant_id: UUID,
        contact_id: UUID,
    ) -> ContactSourceSnapshot | None:
        """返回联系人快照；不存在或属于其他租户时返回 ``None``。"""
        ...


class SqlContactSourceRepository:
    """从 ``contact`` / ``contact_identifier`` 组装快照。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        tenant_id: UUID,
        contact_id: UUID,
    ) -> ContactSourceSnapshot | None:
        contact = await self._session.scalar(
            select(Contact).where(
                Contact.tenant_id == tenant_id,
                Contact.id == contact_id,
                Contact.deleted_at.is_(None),
            )
        )
        if contact is None:
            return None

        identifiers = (
            await self._session.scalars(
                select(ContactIdentifier)
                .where(
                    ContactIdentifier.tenant_id == tenant_id,
                    ContactIdentifier.contact_id == contact_id,
                )
                .order_by(ContactIdentifier.created_at, ContactIdentifier.id)
            )
        ).all()

        def first(identifier_type: ContactIdentifierType) -> ContactIdentifier | None:
            return next(
                (item for item in identifiers if item.identifier_type is identifier_type),
                None,
            )

        email_identifier = first(ContactIdentifierType.EMAIL)
        phone_identifier = first(ContactIdentifierType.PHONE)
        source = next(
            (item.source for item in identifiers if item.source is not None),
            None,
        )

        return ContactSourceSnapshot(
            contact_id=contact.id,
            display_name=contact.display_name,
            email=email_identifier.normalized_value if email_identifier else None,
            phone=phone_identifier.normalized_value if phone_identifier else None,
            company=contact.company,
            source=source or "clientflow",
        )
