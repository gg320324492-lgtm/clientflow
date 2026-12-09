"""Derive a lead's last activity timestamp (OD-05a).

The retention clock for a lead and its AI extraction traces is defined by
OD-05 as *24 months after last activity*. ``lead.updated_at`` is deliberately
**not** used: any system write bumps it and would keep extending the deadline
by another 24 months. The reliable signal is the newest append-only
``lead_activity_event.occurred_at``.

When a lead has no activity rows yet, the lead's own ``created_at`` is the
fallback. A lead that never existed, or whose row is invisible, yields
``None``.

Row visibility is *not* filtered here. The purge job must be able to compute
the clock for rows that are already soft-deleted, so the caller decides which
leads to ask about.

Both functions compute the value for a whole batch in one SQL statement, so a
purge job that handles many leads never falls into an N+1 pattern. The
aggregate join reads the existing
``(tenant_id, lead_id, occurred_at)`` index on ``lead_activity_event``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import Lead, LeadActivityEvent


async def last_activity_by_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_ids: Sequence[UUID],
) -> dict[UUID, datetime]:
    """Return ``{lead_id: last_activity}`` for the requested leads.

    A lead with at least one activity row uses the newest ``occurred_at``;
    otherwise the value falls back to ``lead.created_at``. Leads that do not
    exist are simply absent from the mapping.
    """

    if not lead_ids:
        return {}

    statement = (
        select(
            Lead.id,
            Lead.created_at,
            func.max(LeadActivityEvent.occurred_at),
        )
        .outerjoin(
            LeadActivityEvent,
            and_(
                LeadActivityEvent.tenant_id == Lead.tenant_id,
                LeadActivityEvent.lead_id == Lead.id,
            ),
        )
        .where(
            Lead.tenant_id == tenant_id,
            Lead.id.in_(lead_ids),
        )
        .group_by(Lead.id, Lead.created_at)
    )

    rows = (await session.execute(statement)).all()
    return {
        lead_id: last_occurred_at if last_occurred_at is not None else created_at
        for lead_id, created_at, last_occurred_at in rows
    }


async def last_activity(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
) -> datetime | None:
    """Return one lead's last activity, or ``None`` when it does not exist."""

    values = await last_activity_by_lead(
        session,
        tenant_id=tenant_id,
        lead_ids=[lead_id],
    )
    return values.get(lead_id)
