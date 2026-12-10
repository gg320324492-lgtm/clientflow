"""Event-driven overview metrics (CF-106).

The overview page shows only numbers that can be derived from rows the system
actually stores. There is deliberately no conversion rate or revenue metric:
the schema has no source for one, so inventing it would be misleading.

Metric definitions (all scoped to one tenant):

* ``total_leads`` — live rows in ``lead`` (``deleted_at IS NULL``).
* ``qualification_counts`` — live ``lead`` rows grouped by
  ``qualification_state``. Every state is returned, including zeros, in the
  enum's declared order.
* ``pending_review_count`` — leads whose *latest* routing decision is
  ``needs_review`` and whose decision has not been resolved by a human. This
  mirrors the review queue's "latest decision wins" rule, and excludes
  soft-deleted leads so a metric never counts hidden rows.
* ``run_failures_last_24h`` — ``workflow_run`` rows in
  ``permanently_failed`` whose ``finished_at`` falls inside the window.
* ``runs_awaiting_review`` — ``workflow_run`` rows in ``waiting_for_review``.

``pending_review_count`` and ``runs_awaiting_review`` are deliberately two
separate numbers. The first counts *leads* whose routing decision asked for a
person; the second counts *workflow runs* parked by a ``HumanReview`` node
(CF-136). Collapsing them would make one number mean two things, and before
CF-139 the only visible one was the lead count — which is always zero while
``Qualify`` has no executor, so an operator reading the overview was told
"nothing awaits review" while a run sat parked. See CF-139.

``workflow_run`` has no ``deleted_at``: OD-05 purges runs by cascading from the
lead they belong to, so a parked run of a purged lead cannot outlive it. The
count therefore needs no soft-delete filter of its own.

Time and freshness: every comparison uses the database clock through
:func:`due_reference`, never the application host clock. ``generated_at`` is
read from ``now()`` in the same request, so clients can tell how fresh the
numbers are. Counts are read as several statements inside one request; they
are a best-effort snapshot rather than a cross-statement transaction snapshot.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, cast
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import Lead, QualificationState
from backend.leads.qualification.routing import RoutingOutcome
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review.models import LeadReviewResolution
from backend.shared.database.clock import due_reference
from backend.workflows.runtime.models import WorkflowRun, WorkflowRunState

OVERVIEW_WINDOW_HOURS = 24


@dataclass(frozen=True, slots=True)
class QualificationCount:
    """Number of leads currently in one qualification state."""

    state: QualificationState
    count: int


@dataclass(frozen=True, slots=True)
class OverviewSummary:
    """The tenant's event-driven overview numbers."""

    total_leads: int
    qualification_counts: Sequence[QualificationCount]
    pending_review_count: int
    runs_awaiting_review: int
    run_failures_last_24h: int
    generated_at: datetime
    window_hours: int


class OverviewRepository(Protocol):
    """Read-only persistence boundary for the overview summary."""

    async def summarize(
        self,
        *,
        tenant_id: UUID,
        window_hours: int,
    ) -> OverviewSummary:
        """Return the tenant's current summary."""
        ...


class SqlOverviewRepository:
    """PostgreSQL implementation; every query filters on ``tenant_id``."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def summarize(
        self,
        *,
        tenant_id: UUID,
        window_hours: int,
    ) -> OverviewSummary:
        total_leads = int(
            await self._session.scalar(
                select(func.count())
                .select_from(Lead)
                .where(
                    Lead.tenant_id == tenant_id,
                    Lead.deleted_at.is_(None),
                ),
            )
            or 0,
        )
        qualification_counts = await self._qualification_counts(tenant_id)
        pending_review_count = await self._pending_review_count(tenant_id)
        runs_awaiting_review = await self._runs_awaiting_review(tenant_id)
        run_failures = await self._run_failures(tenant_id, window_hours=window_hours)
        generated_at = await self._generated_at()
        return OverviewSummary(
            total_leads=total_leads,
            qualification_counts=qualification_counts,
            pending_review_count=pending_review_count,
            runs_awaiting_review=runs_awaiting_review,
            run_failures_last_24h=run_failures,
            generated_at=generated_at,
            window_hours=window_hours,
        )

    async def _qualification_counts(
        self,
        tenant_id: UUID,
    ) -> tuple[QualificationCount, ...]:
        result = await self._session.execute(
            select(Lead.qualification_state, func.count())
            .where(
                Lead.tenant_id == tenant_id,
                Lead.deleted_at.is_(None),
            )
            .group_by(Lead.qualification_state),
        )
        counts = {state: int(count) for state, count in result.all()}
        return tuple(
            QualificationCount(state=state, count=counts.get(state, 0))
            for state in QualificationState
        )

    async def _pending_review_count(self, tenant_id: UUID) -> int:
        ranked_decisions = (
            select(
                LeadRoutingDecision.id.label("decision_id"),
                LeadRoutingDecision.lead_id.label("lead_id"),
                LeadRoutingDecision.outcome.label("outcome"),
                func.row_number()
                .over(
                    partition_by=LeadRoutingDecision.lead_id,
                    order_by=(
                        LeadRoutingDecision.created_at.desc(),
                        LeadRoutingDecision.id.desc(),
                    ),
                )
                .label("row_number"),
            )
            .where(LeadRoutingDecision.tenant_id == tenant_id)
            .subquery()
        )
        pending = await self._session.scalar(
            select(func.count())
            .select_from(ranked_decisions)
            .where(
                ranked_decisions.c.row_number == 1,
                ranked_decisions.c.outcome == RoutingOutcome.NEEDS_REVIEW.value,
                ~exists(
                    select(LeadReviewResolution.id).where(
                        LeadReviewResolution.tenant_id == tenant_id,
                        LeadReviewResolution.routing_decision_id == ranked_decisions.c.decision_id,
                    ),
                ),
                # A soft-deleted lead must not keep contributing to a metric.
                ~exists(
                    select(Lead.id).where(
                        Lead.tenant_id == tenant_id,
                        Lead.id == ranked_decisions.c.lead_id,
                        Lead.deleted_at.is_not(None),
                    ),
                ),
            ),
        )
        return int(pending or 0)

    async def _runs_awaiting_review(self, tenant_id: UUID) -> int:
        """Count runs parked by a human-review node (CF-139).

        One run may park several steps, but the operator acts on the run, so
        the run is the unit. ``workflow_run`` has no ``deleted_at``; a purged
        lead cascades its runs away (OD-05), so no extra filter is needed.
        """
        awaiting = await self._session.scalar(
            select(func.count())
            .select_from(WorkflowRun)
            .where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.state == WorkflowRunState.WAITING_FOR_REVIEW.value,
            ),
        )
        return int(awaiting or 0)

    async def _run_failures(self, tenant_id: UUID, *, window_hours: int) -> int:
        cutoff = due_reference(None) - timedelta(hours=window_hours)
        failures = await self._session.scalar(
            select(func.count())
            .select_from(WorkflowRun)
            .where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.state == WorkflowRunState.PERMANENTLY_FAILED.value,
                WorkflowRun.finished_at.is_not(None),
                WorkflowRun.finished_at >= cutoff,
            ),
        )
        return int(failures or 0)

    async def _generated_at(self) -> datetime:
        generated_at = await self._session.scalar(select(func.now()))
        if generated_at is None:
            raise RuntimeError("The database clock returned no timestamp.")
        return cast(datetime, generated_at)


class OverviewService:
    """Read-only application service behind the overview route."""

    def __init__(self, repository: OverviewRepository) -> None:
        self._repository = repository

    async def get_summary(self, *, tenant_id: UUID) -> OverviewSummary:
        """Return the tenant's overview summary."""
        return await self._repository.summarize(
            tenant_id=tenant_id,
            window_hours=OVERVIEW_WINDOW_HOURS,
        )
