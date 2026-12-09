"""Database boundary for follow-up stops (CF-065).

Every lookup is tenant-scoped. ``insert_stop`` claims the idempotency key with
``ON CONFLICT DO NOTHING`` rather than a read-then-write: two concurrent
deliveries of the same event therefore produce one row and one side effect,
without an aborted transaction.

None of these helpers commits. The service calls them inside the caller's
transaction so the stop row, the cancelled run(s) and the lead activity entry
become visible together.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import Lead
from backend.workflows.runtime.models import WorkflowRun, WorkflowRunState
from backend.workflows.stops.models import FollowupStop, FollowupStopReason, FollowupStopSource


class SqlFollowupStopRepository:
    """Persistence operations used by :class:`FollowupStopService`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lead_exists(self, tenant_id: UUID, lead_id: UUID) -> bool:
        """Return whether the lead belongs to this tenant."""
        result = await self._session.execute(
            select(Lead.id).where(
                Lead.tenant_id == tenant_id,
                Lead.id == lead_id,
                Lead.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none() is not None

    async def get_by_idempotency_key(
        self, tenant_id: UUID, idempotency_key: str
    ) -> FollowupStop | None:
        result = await self._session.execute(
            select(FollowupStop).where(
                FollowupStop.tenant_id == tenant_id,
                FollowupStop.idempotency_key == idempotency_key,
            )
        )
        return result.scalar_one_or_none()

    async def insert_stop(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        workflow_run_id: UUID | None,
        reason: FollowupStopReason,
        source: FollowupStopSource,
        idempotency_key: str,
        occurred_at: datetime,
        audit_summary: str | None,
        payload_metadata: dict[str, object] | None,
    ) -> FollowupStop | None:
        """Insert once, or return ``None`` when the key already exists."""
        statement = (
            pg_insert(FollowupStop)
            .values(
                tenant_id=tenant_id,
                lead_id=lead_id,
                workflow_run_id=workflow_run_id,
                reason=reason,
                source=source,
                idempotency_key=idempotency_key,
                occurred_at=occurred_at,
                audit_summary=audit_summary,
                payload_metadata=payload_metadata,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "idempotency_key"])
            .returning(FollowupStop.id)
        )
        result = await self._session.execute(statement)
        new_id = result.scalar_one_or_none()
        if new_id is None:
            return None
        return await self._session.get(FollowupStop, new_id)

    async def lock_run(self, tenant_id: UUID, run_id: UUID) -> WorkflowRun | None:
        """Load one run for update; a cross-tenant id behaves as missing."""
        result = await self._session.execute(
            select(WorkflowRun)
            .where(WorkflowRun.tenant_id == tenant_id, WorkflowRun.id == run_id)
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def lock_stoppable_runs(
        self,
        tenant_id: UUID,
        lead_id: UUID,
        *,
        stoppable_states: Sequence[WorkflowRunState],
    ) -> list[WorkflowRun]:
        """Lock the lead's runs that are still able to perform future work."""
        result = await self._session.execute(
            select(WorkflowRun)
            .where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.lead_id == lead_id,
                WorkflowRun.state.in_(list(stoppable_states)),
            )
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
            .with_for_update()
        )
        return list(result.scalars().all())

    async def cancel_run(self, tenant_id: UUID, run_id: UUID) -> None:
        """Move a run to ``cancelled`` using the database clock for ``finished_at``.

        The caller has already validated the transition against the state
        machine. ``func.now()`` keeps the terminal timestamp on the same clock
        that validates ``finished_at >= started_at``.
        """
        await self._session.execute(
            update(WorkflowRun)
            .where(WorkflowRun.tenant_id == tenant_id, WorkflowRun.id == run_id)
            .values(state=WorkflowRunState.CANCELLED, finished_at=func.now())
        )

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> list[FollowupStop]:
        """Return the lead's stops, newest event first, never in insert order."""
        result = await self._session.execute(
            select(FollowupStop)
            .where(
                FollowupStop.tenant_id == tenant_id,
                FollowupStop.lead_id == lead_id,
            )
            .order_by(FollowupStop.occurred_at.desc(), FollowupStop.id.desc())
        )
        return list(result.scalars().all())
