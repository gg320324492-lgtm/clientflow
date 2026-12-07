"""Persistence boundary for routing decisions (CF-053).

Every read and write is scoped by ``tenant_id``; another tenant's routing
decisions behave exactly like missing ones. Rows are append-only: this module
never updates or deletes a decision, because the history is the audit trail.

Ordering is ``(created_at, id)`` so two decisions written in the same
transaction still have a stable, reproducible order.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.qualification.routing_models import LeadRoutingDecision


class LeadRoutingDecisionRepository(Protocol):
    """Operations the routing service needs from durable storage."""

    async def save(self, decision: LeadRoutingDecision) -> None:
        """Stage one new decision row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadRoutingDecision]:
        """Return every decision for a lead, oldest first."""
        ...

    async def get_latest(self, tenant_id: UUID, lead_id: UUID) -> LeadRoutingDecision | None:
        """Return the newest decision for a lead, or ``None``."""
        ...


class SqlLeadRoutingDecisionRepository:
    """SQLAlchemy implementation bound to one async session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, decision: LeadRoutingDecision) -> None:
        self._session.add(decision)
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadRoutingDecision]:
        statement = (
            select(LeadRoutingDecision)
            .where(
                LeadRoutingDecision.tenant_id == tenant_id,
                LeadRoutingDecision.lead_id == lead_id,
            )
            .order_by(LeadRoutingDecision.created_at, LeadRoutingDecision.id)
        )
        result = await self._session.execute(statement)
        return result.scalars().all()

    async def get_latest(self, tenant_id: UUID, lead_id: UUID) -> LeadRoutingDecision | None:
        statement = (
            select(LeadRoutingDecision)
            .where(
                LeadRoutingDecision.tenant_id == tenant_id,
                LeadRoutingDecision.lead_id == lead_id,
            )
            .order_by(
                LeadRoutingDecision.created_at.desc(),
                LeadRoutingDecision.id.desc(),
            )
            .limit(1)
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()
