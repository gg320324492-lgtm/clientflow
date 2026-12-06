"""Persistence boundary for GoHighLevel connections (CF-032).

Every lookup is scoped by ``tenant_id`` supplied by the caller. A connection id
owned by another tenant behaves exactly like a missing one, so the API cannot be
used to probe tenant boundaries. The audit table is written in the same
transaction as the lifecycle mutation it records.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.integrations.highlevel.models import (
    HighLevelConnection,
    HighLevelConnectionAudit,
)


class HighLevelConnectionRepository(Protocol):
    """Persistence operations used by :class:`HighLevelConnectionService`."""

    async def list_connections(self, tenant_id: UUID) -> Sequence[HighLevelConnection]:
        """Return the tenant's connections, newest first."""
        ...

    async def get_connection(
        self, tenant_id: UUID, connection_id: UUID
    ) -> HighLevelConnection | None:
        """Return one tenant-owned connection, or ``None``."""
        ...

    async def location_taken(
        self,
        tenant_id: UUID,
        location_id: str,
        *,
        exclude_connection_id: UUID | None = None,
    ) -> bool:
        """Whether the tenant already stores this location."""
        ...

    async def add_connection(self, connection: HighLevelConnection) -> None:
        """Stage a new connection row."""
        ...

    async def add_audit(self, audit: HighLevelConnectionAudit) -> None:
        """Stage a lifecycle audit row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...


class SqlHighLevelConnectionRepository:
    """SQLAlchemy-backed connection repository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_connections(self, tenant_id: UUID) -> Sequence[HighLevelConnection]:
        result = await self._session.execute(
            select(HighLevelConnection)
            .where(HighLevelConnection.tenant_id == tenant_id)
            .order_by(HighLevelConnection.created_at.desc(), HighLevelConnection.id.desc())
        )
        return result.scalars().all()

    async def get_connection(
        self, tenant_id: UUID, connection_id: UUID
    ) -> HighLevelConnection | None:
        result = await self._session.execute(
            select(HighLevelConnection).where(
                HighLevelConnection.tenant_id == tenant_id,
                HighLevelConnection.id == connection_id,
            )
        )
        return result.scalar_one_or_none()

    async def location_taken(
        self,
        tenant_id: UUID,
        location_id: str,
        *,
        exclude_connection_id: UUID | None = None,
    ) -> bool:
        statement = select(HighLevelConnection.id).where(
            HighLevelConnection.tenant_id == tenant_id,
            HighLevelConnection.location_id == location_id,
        )
        if exclude_connection_id is not None:
            statement = statement.where(HighLevelConnection.id != exclude_connection_id)
        result = await self._session.execute(statement.limit(1))
        return result.scalar_one_or_none() is not None

    async def add_connection(self, connection: HighLevelConnection) -> None:
        self._session.add(connection)

    async def add_audit(self, audit: HighLevelConnectionAudit) -> None:
        self._session.add(audit)

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
