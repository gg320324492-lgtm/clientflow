"""Lead note semantics (CF-166).

``LeadActivityType.NOTE`` and the activity timeline existed before this module,
but no production code ever appended a ``note`` event, so operators had no way
to record a manual note. The write path keeps the append-only contract:

* the note is trimmed and must be 1..500 characters after trimming;
* a lead of another tenant or a soft-deleted lead behaves like a missing one;
* the lead row is locked before the append so concurrent notes serialize;
* exactly one ``note`` activity event is appended with ``actor_type=user`` and
  the caller's membership id;
* ``occurred_at`` is left to the database clock.

The function does not commit: the caller owns the transaction boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
)

NOTE_MIN_LENGTH = 1
NOTE_MAX_LENGTH = 500


class LeadNoteError(Exception):
    """A lead note the caller cannot satisfy."""

    status_code: int = 422
    code: str = "invalid_note"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidLeadNote(LeadNoteError):
    """The note is empty or longer than the stored summary allows."""

    status_code = 422
    code = "invalid_note"

    def __init__(self) -> None:
        super().__init__(
            f"A note must contain between {NOTE_MIN_LENGTH} and {NOTE_MAX_LENGTH} characters."
        )


class NoteLeadNotFound(LeadNoteError):
    """The lead does not exist in the caller's tenant, or is soft-deleted."""

    status_code = 404
    code = "lead_not_found"

    def __init__(self) -> None:
        super().__init__("The lead was not found.")


@dataclass(frozen=True, slots=True)
class LeadNoteResult:
    """The appended activity event, projected for the write response."""

    id: UUID
    note: str
    occurred_at: datetime


async def add_lead_note(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    note: str,
    actor_membership_id: UUID,
    actor_type: LeadActivityActorType = LeadActivityActorType.USER,
) -> LeadNoteResult:
    """Append one ``note`` activity event to a tenant-scoped lead.

    The note is trimmed before validation; ``1..500`` refers to the trimmed
    text. A foreign or soft-deleted lead raises ``NoteLeadNotFound`` and writes
    nothing.
    """
    stripped = note.strip()
    if not NOTE_MIN_LENGTH <= len(stripped) <= NOTE_MAX_LENGTH:
        raise InvalidLeadNote()

    lead = await session.scalar(
        select(Lead)
        .where(
            Lead.tenant_id == tenant_id,
            Lead.id == lead_id,
            Lead.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if lead is None:
        raise NoteLeadNotFound()

    event = LeadActivityEvent(
        tenant_id=tenant_id,
        lead_id=lead_id,
        activity_type=LeadActivityType.NOTE,
        actor_type=actor_type,
        actor_id=actor_membership_id,
        summary=stripped,
        payload_metadata=None,
    )
    session.add(event)
    await session.flush()
    await session.refresh(event)
    return LeadNoteResult(
        id=event.id,
        note=stripped,
        occurred_at=event.occurred_at,
    )
