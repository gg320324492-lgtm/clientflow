"""Persistence boundary for versioned extraction results (CF-051).

Every read and write is scoped by ``tenant_id``; a lead that belongs to another
tenant behaves exactly like a missing one. Version allocation is intentionally
kept in the repository so the service never invents a version number:

* ``next_version`` returns ``MAX(version) + 1`` for the lead, or ``1``;
* the unique ``(tenant_id, lead_id, version)`` constraint is the final guard
  against two concurrent appends claiming the same number.

A concurrent collision therefore surfaces as an integrity error instead of a
silent overwrite; the caller may reload and append again. Historical rows are
never updated or deleted by this module.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.qualification.models import LeadExtractionResult


class LeadExtractionResultRepository(Protocol):
    """Operations the extraction service needs from durable storage."""

    async def next_version(self, tenant_id: UUID, lead_id: UUID) -> int:
        """Return the next append-only version number for one lead."""
        ...

    async def save(self, result: LeadExtractionResult) -> None:
        """Stage one new result row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadExtractionResult]:
        """Return every version for a lead, oldest first."""
        ...

    async def get_latest(self, tenant_id: UUID, lead_id: UUID) -> LeadExtractionResult | None:
        """Return the highest version for a lead, or ``None``."""
        ...


class SqlLeadExtractionResultRepository:
    """SQLAlchemy implementation bound to one async session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def next_version(self, tenant_id: UUID, lead_id: UUID) -> int:
        statement = select(func.coalesce(func.max(LeadExtractionResult.version), 0)).where(
            LeadExtractionResult.tenant_id == tenant_id,
            LeadExtractionResult.lead_id == lead_id,
        )
        current = (await self._session.execute(statement)).scalar_one()
        return int(current) + 1

    async def save(self, result: LeadExtractionResult) -> None:
        self._session.add(result)
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadExtractionResult]:
        statement = (
            select(LeadExtractionResult)
            .where(
                LeadExtractionResult.tenant_id == tenant_id,
                LeadExtractionResult.lead_id == lead_id,
                LeadExtractionResult.deleted_at.is_(None),
            )
            .order_by(LeadExtractionResult.version.asc())
        )
        return tuple((await self._session.execute(statement)).scalars())

    async def get_latest(self, tenant_id: UUID, lead_id: UUID) -> LeadExtractionResult | None:
        statement = (
            select(LeadExtractionResult)
            .where(
                LeadExtractionResult.tenant_id == tenant_id,
                LeadExtractionResult.lead_id == lead_id,
                LeadExtractionResult.deleted_at.is_(None),
            )
            .order_by(LeadExtractionResult.version.desc())
            .limit(1)
        )
        return (await self._session.execute(statement)).scalar_one_or_none()
