"""Read-only contact summaries for ambiguous review steps (CF-143).

Only identity fields that are safe in an operator-facing summary leave this
module: the contact id, its display name and company. Email addresses, phone
numbers and every other identifier stay in ``contact_identifier`` and never
reach an API response.

The read is tenant-scoped and skips soft-deleted contacts, matching the read
boundary used by the lead detail projection.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import Contact


@dataclass(frozen=True, slots=True)
class ContactSummary:
    """The safe, operator-facing identity of a contact."""

    id: UUID
    display_name: str
    company: str | None


class ContactSummaryRepository(Protocol):
    """Read-only lookup of contact summaries scoped to one tenant."""

    async def list_summaries(
        self,
        *,
        tenant_id: UUID,
        contact_ids: Sequence[UUID],
    ) -> list[ContactSummary]:
        """Return summaries for the caller-owned, still-live contacts."""
        ...


class SqlContactSummaryRepository:
    """PostgreSQL implementation; tenant scope is part of every query."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_summaries(
        self,
        *,
        tenant_id: UUID,
        contact_ids: Sequence[UUID],
    ) -> list[ContactSummary]:
        if not contact_ids:
            return []
        rows = await self._session.execute(
            select(Contact.id, Contact.display_name, Contact.company).where(
                Contact.tenant_id == tenant_id,
                Contact.id.in_(list(contact_ids)),
                Contact.deleted_at.is_(None),
            )
        )
        by_id = {row.id: row for row in rows}
        # Preserve the order the caller asked for so the candidate list stays
        # stable across requests.
        return [
            ContactSummary(id=contact_id, display_name=row.display_name, company=row.company)
            for contact_id in contact_ids
            if (row := by_id.get(contact_id)) is not None
        ]
