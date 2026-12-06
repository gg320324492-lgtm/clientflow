"""Persistence boundary for short-lived action proposals (CF-110).

Every lookup is tenant-scoped: a proposal owned by another tenant behaves like
a missing one. Confirmation locks the row (``SELECT ... FOR UPDATE``) so two
concurrent confirmations cannot both redeem the same single-use token.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.workflows.runtime.models import ActionProposal


class ActionProposalRepository(Protocol):
    """Persistence operations used by the proposal service."""

    async def get(
        self,
        tenant_id: UUID,
        proposal_id: UUID,
        *,
        for_update: bool = False,
    ) -> ActionProposal | None:
        """Return one tenant-owned proposal, optionally row-locked."""
        ...

    async def add(self, proposal: ActionProposal) -> None:
        """Insert a new proposal."""
        ...

    async def commit(self) -> None:
        """Commit the current unit of work."""
        ...

    async def rollback(self) -> None:
        """Discard the current unit of work."""
        ...


class SqlActionProposalRepository:
    """SQLAlchemy implementation used by the API."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        tenant_id: UUID,
        proposal_id: UUID,
        *,
        for_update: bool = False,
    ) -> ActionProposal | None:
        statement = select(ActionProposal).where(
            ActionProposal.tenant_id == tenant_id,
            ActionProposal.id == proposal_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def add(self, proposal: ActionProposal) -> None:
        self._session.add(proposal)
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
