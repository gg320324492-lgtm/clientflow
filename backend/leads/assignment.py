"""Lead assignment semantics shared by the assistant and the direct API (CF-160).

``Lead.assigned_membership_id`` existed before this module, but the only writer
was the confirmed-assistant-action adapter (CF-082). The direct API needs the
same invariants:

* the assignee must be an ``active`` membership **of the same tenant**;
* a soft-deleted or foreign lead behaves like a missing one;
* assigning the current owner again is a no-op (no duplicate activity);
* a real change appends one ``assigned`` activity event.

The function does not commit: the caller owns the transaction boundary.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import Membership, MembershipStatus
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
)


class LeadAssignmentError(Exception):
    """A lead assignment the caller cannot satisfy."""

    status_code: int = 400
    code: str = "lead_assignment_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class AssignmentLeadNotFound(LeadAssignmentError):
    """The lead does not exist in the caller's tenant, or is soft-deleted."""

    status_code = 404
    code = "lead_not_found"

    def __init__(self) -> None:
        super().__init__("The lead was not found.")


class AssignmentAssigneeNotFound(LeadAssignmentError):
    """The assignee membership does not exist in the caller's tenant."""

    status_code = 404
    code = "assignee_not_found"

    def __init__(self) -> None:
        super().__init__("The assignee was not found in this workspace.")


class AssignmentAssigneeInactive(LeadAssignmentError):
    """The assignee exists but its membership is not active."""

    status_code = 422
    code = "assignee_inactive"

    def __init__(self) -> None:
        super().__init__("Only an active member can own a lead.")


@dataclass(frozen=True, slots=True)
class LeadAssignmentResult:
    """The lead's assignment after one call."""

    lead_id: UUID
    assigned_membership_id: UUID | None
    changed: bool


async def _require_active_assignee(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    assignee_membership_id: UUID | None,
) -> None:
    """Reject a foreign or inactive assignee before any lead is locked."""
    if assignee_membership_id is None:
        return
    assignee_status = await session.scalar(
        select(Membership.status).where(
            Membership.tenant_id == tenant_id,
            Membership.id == assignee_membership_id,
        )
    )
    if assignee_status is None:
        raise AssignmentAssigneeNotFound()
    if assignee_status is not MembershipStatus.ACTIVE:
        raise AssignmentAssigneeInactive()


async def assign_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    assignee_membership_id: UUID | None,
    actor_membership_id: UUID,
    actor_type: LeadActivityActorType,
    occurred_at: datetime | None = None,
    summary: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> LeadAssignmentResult:
    """Assign (or clear) one lead and append a single activity entry.

    ``assignee_membership_id=None`` clears the assignment. The lead row is
    locked before the comparison so two concurrent assignments cannot both
    append an event for the same transition.
    """
    await _require_active_assignee(
        session,
        tenant_id=tenant_id,
        assignee_membership_id=assignee_membership_id,
    )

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
        raise AssignmentLeadNotFound()

    previous = lead.assigned_membership_id
    if previous == assignee_membership_id:
        return LeadAssignmentResult(
            lead_id=lead_id,
            assigned_membership_id=previous,
            changed=False,
        )

    lead.assigned_membership_id = assignee_membership_id
    event_metadata: dict[str, object] = {
        "previous_membership_id": str(previous) if previous is not None else None,
        "assignee_membership_id": (
            str(assignee_membership_id) if assignee_membership_id is not None else None
        ),
    }
    if metadata is not None:
        event_metadata.update(metadata)

    event_kwargs: dict[str, object] = {
        "tenant_id": tenant_id,
        "lead_id": lead_id,
        "activity_type": LeadActivityType.ASSIGNED,
        "actor_type": actor_type,
        "actor_id": actor_membership_id,
        "summary": summary
        or (
            "Lead assigned to a workspace member."
            if assignee_membership_id is not None
            else "Lead assignment cleared."
        ),
        "payload_metadata": event_metadata,
    }
    if occurred_at is not None:
        event_kwargs["occurred_at"] = occurred_at
    session.add(LeadActivityEvent(**event_kwargs))
    await session.flush()
    return LeadAssignmentResult(
        lead_id=lead_id,
        assigned_membership_id=assignee_membership_id,
        changed=True,
    )


@dataclass(frozen=True, slots=True)
class BulkLeadAssignmentResult:
    """Outcome of one all-or-nothing batch assignment."""

    requested: int
    changed: int
    lead_ids: tuple[UUID, ...]


async def bulk_assign_leads(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_ids: Sequence[UUID],
    assignee_membership_id: UUID | None,
    actor_membership_id: UUID,
    actor_type: LeadActivityActorType,
) -> BulkLeadAssignmentResult:
    """Assign (or clear) many leads as one unit (CF-167).

    The batch is all-or-nothing: the assignee is validated once, every target
    lead is locked in id order before any write, and a single missing,
    soft-deleted or foreign lead aborts the whole batch. The caller must let
    the exception escape without committing so the transaction rolls back.

    Lead ids are deduplicated; ``requested`` counts unique ids and ``changed``
    counts leads whose owner actually moved. Repeating the call with the same
    assignee is idempotent and appends no further activity.
    """
    unique_ids = tuple(sorted(set(lead_ids)))
    await _require_active_assignee(
        session,
        tenant_id=tenant_id,
        assignee_membership_id=assignee_membership_id,
    )

    locked_ids = tuple(
        await session.scalars(
            select(Lead.id)
            .where(
                Lead.tenant_id == tenant_id,
                Lead.id.in_(unique_ids),
                Lead.deleted_at.is_(None),
            )
            .order_by(Lead.id)
            .with_for_update()
        )
    )
    if len(locked_ids) != len(unique_ids):
        raise AssignmentLeadNotFound()

    changed = 0
    for lead_id in unique_ids:
        result = await assign_lead(
            session,
            tenant_id=tenant_id,
            lead_id=lead_id,
            assignee_membership_id=assignee_membership_id,
            actor_membership_id=actor_membership_id,
            actor_type=actor_type,
        )
        changed += int(result.changed)

    return BulkLeadAssignmentResult(
        requested=len(unique_ids),
        changed=changed,
        lead_ids=unique_ids,
    )
