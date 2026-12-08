"""Persistence boundary for email connections and sender identities (CF-118).

Every lookup is scoped by the ``tenant_id`` supplied by the service from the
server-derived :class:`~backend.identity.tenant.context.TenantContext`. A row
owned by another tenant behaves exactly like a missing row, so the API cannot
be used to probe tenant boundaries.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.integrations.email.connection.models import (
    EmailConnection,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
)


class EmailConnectionRepository(Protocol):
    """Persistence operations used by :class:`EmailConnectionService`."""

    async def list_connections(self, tenant_id: UUID) -> Sequence[EmailConnection]:
        """Return the tenant's connections, newest first."""
        ...

    async def get_connection(self, tenant_id: UUID, connection_id: UUID) -> EmailConnection | None:
        """Return one tenant-owned connection, or ``None``."""
        ...

    async def connection_taken(
        self, tenant_id: UUID, provider: EmailProvider, region: EmailRegion
    ) -> bool:
        """Whether the tenant already stores this provider/region pair."""
        ...

    async def add_connection(self, connection: EmailConnection) -> None:
        """Stage a new connection row."""
        ...

    async def list_senders(self, tenant_id: UUID) -> Sequence[EmailSenderIdentity]:
        """Return the tenant's sender identities, newest first."""
        ...

    async def get_sender(self, tenant_id: UUID, sender_id: UUID) -> EmailSenderIdentity | None:
        """Return one tenant-owned sender identity, or ``None``."""
        ...

    async def get_sender_by_address(
        self, tenant_id: UUID, from_address: str
    ) -> EmailSenderIdentity | None:
        """Return one tenant-owned sender identity by normalized address."""
        ...

    async def sender_taken(self, tenant_id: UUID, from_address: str) -> bool:
        """Whether the tenant already stores this from address."""
        ...

    async def add_sender(self, sender: EmailSenderIdentity) -> None:
        """Stage a new sender identity row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...


class SqlEmailConnectionRepository:
    """SQLAlchemy-backed connection repository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_connections(self, tenant_id: UUID) -> Sequence[EmailConnection]:
        result = await self._session.scalars(
            select(EmailConnection)
            .where(EmailConnection.tenant_id == tenant_id)
            .order_by(EmailConnection.created_at.desc(), EmailConnection.id.desc())
        )
        return result.all()

    async def get_connection(self, tenant_id: UUID, connection_id: UUID) -> EmailConnection | None:
        return await self._session.scalar(
            select(EmailConnection).where(
                EmailConnection.tenant_id == tenant_id,
                EmailConnection.id == connection_id,
            )
        )

    async def connection_taken(
        self, tenant_id: UUID, provider: EmailProvider, region: EmailRegion
    ) -> bool:
        found = await self._session.scalar(
            select(EmailConnection.id).where(
                EmailConnection.tenant_id == tenant_id,
                EmailConnection.provider == provider,
                EmailConnection.region == region,
            )
        )
        return found is not None

    async def add_connection(self, connection: EmailConnection) -> None:
        self._session.add(connection)

    async def list_senders(self, tenant_id: UUID) -> Sequence[EmailSenderIdentity]:
        result = await self._session.scalars(
            select(EmailSenderIdentity)
            .where(EmailSenderIdentity.tenant_id == tenant_id)
            .order_by(EmailSenderIdentity.created_at.desc(), EmailSenderIdentity.id.desc())
        )
        return result.all()

    async def get_sender(self, tenant_id: UUID, sender_id: UUID) -> EmailSenderIdentity | None:
        return await self._session.scalar(
            select(EmailSenderIdentity).where(
                EmailSenderIdentity.tenant_id == tenant_id,
                EmailSenderIdentity.id == sender_id,
            )
        )

    async def get_sender_by_address(
        self, tenant_id: UUID, from_address: str
    ) -> EmailSenderIdentity | None:
        return await self._session.scalar(
            select(EmailSenderIdentity).where(
                EmailSenderIdentity.tenant_id == tenant_id,
                EmailSenderIdentity.from_address == from_address,
            )
        )

    async def sender_taken(self, tenant_id: UUID, from_address: str) -> bool:
        found = await self._session.scalar(
            select(EmailSenderIdentity.id).where(
                EmailSenderIdentity.tenant_id == tenant_id,
                EmailSenderIdentity.from_address == from_address,
            )
        )
        return found is not None

    async def add_sender(self, sender: EmailSenderIdentity) -> None:
        self._session.add(sender)

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()


__all__ = ["EmailConnectionRepository", "SqlEmailConnectionRepository"]
