"""Persistence boundary for workflow runs and step runs (CF-041).

Every lookup is tenant-scoped. A run or step owned by another tenant behaves
exactly like a missing one, so the API cannot probe tenant boundaries.
Mutating service methods lock the aggregate row (``SELECT ... FOR UPDATE``)
before reading the next attempt number or applying a state change.

The repository inserts attempts only. The service may advance an attempt once
from ``started`` to a terminal result; it never deletes or renumbers one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import Membership, User
from backend.shared.database.clock import due_reference
from backend.workflows.definitions.models import WorkflowDefinition, WorkflowVersion
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepDependency,
    WorkflowStepReview,
    WorkflowStepRun,
)


@dataclass(frozen=True, slots=True)
class StepReviewRecord:
    """One append-only review row plus the human label of its actor (CF-140).

    ``actor_label`` is resolved at the persistence boundary because only the
    SQL session can join ``membership`` and ``app_user``. The label rule is:
    the user's ``display_name`` when it is non-empty, otherwise their login
    ``email``. This is intentionally the *only* place where an operator's
    email is projected into the run activity API:

    * a name is what an audit reader needs to answer "who decided this?";
    * provider summaries elsewhere are redacted, but an actor label is not a
      payload — it identifies the authenticated person who took the action;
    * accounts created before ``display_name`` was populated have no name to
      show, and a raw UUID would make the audit trail unreadable, so the email
      (already the login the operator uses for this workspace) is the fallback.
    """

    id: UUID
    tenant_id: UUID
    run_id: UUID
    step_id: UUID
    actor_membership_id: UUID
    actor_label: str
    decision: str
    reason: str
    created_at: datetime


class WorkflowRuntimeRepository(Protocol):
    """Persistence operations used by the runtime service."""

    async def get_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowRun | None:
        """Return one tenant-owned run, optionally row-locked."""
        ...

    async def list_runs(
        self,
        tenant_id: UUID,
        *,
        state: WorkflowRunState | None = None,
        workflow_id: UUID | None = None,
        lead_id: UUID | None = None,
        source: str | None = None,
        error_code: str | None = None,
        started_after: datetime | None = None,
        started_before: datetime | None = None,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
        limit: int = 50,
    ) -> Sequence[WorkflowRun]:
        """Return the tenant's runs, newest first.

        The optional filters back the CF-045 activity feed. ``source`` is
        ``"event"`` or ``"manual"``; ``error_code`` matches a run that has a
        step with that safe error. ``before_created_at``/``before_id`` form
        the opaque cursor pair.
        """
        ...

    async def get_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowStepRun | None:
        """Return one tenant-owned step run, optionally row-locked."""
        ...

    async def is_step_wait_due(self, tenant_id: UUID, step_run_id: UUID) -> bool:
        """Return whether a step's persisted ``due_at`` is at or before now.

        PostgreSQL evaluates the comparison so a wake-up decision uses the
        same clock that wrote ``due_at``. A ``NULL`` due time is not due.
        """
        ...

    async def refresh_step(
        self,
        step_run: WorkflowStepRun,
        attribute_names: list[str],
    ) -> None:
        """Reload database-generated attributes on a step instance."""
        ...

    async def get_step_by_node(
        self,
        tenant_id: UUID,
        run_id: UUID,
        node_id: str,
    ) -> WorkflowStepRun | None:
        """Return the run's step for a graph node, if it exists."""
        ...

    async def list_steps(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[WorkflowStepRun]:
        """Return the run's steps oldest first."""
        ...

    async def get_active_attempt(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowStepAttempt | None:
        """Return the single ``started`` attempt of a step, if any."""
        ...

    async def max_attempt_number(self, tenant_id: UUID, step_run_id: UUID) -> int:
        """Return the highest attempt number already recorded (0 if none)."""
        ...

    async def list_attempts(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> Sequence[WorkflowStepAttempt]:
        """Return every attempt of the step, oldest first."""
        ...

    async def get_version(
        self,
        tenant_id: UUID,
        version_id: UUID,
    ) -> WorkflowVersion | None:
        """Return a tenant-owned workflow version, if it exists."""
        ...

    async def get_definition(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowDefinition | None:
        """Return the definition that owns a version (CF-113 pause check)."""
        ...

    async def add_run(self, run: WorkflowRun) -> None:
        """Insert a new run."""
        ...

    async def add_step(self, step_run: WorkflowStepRun) -> None:
        """Insert a new step run."""
        ...

    async def add_attempt(self, attempt: WorkflowStepAttempt) -> None:
        """Insert one append-only attempt row."""
        ...

    async def add_step_dependency(self, dependency: WorkflowStepDependency) -> None:
        """Insert one graph edge between two steps of the same run (CF-133)."""
        ...

    async def list_step_dependencies(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[WorkflowStepDependency]:
        """Return the run's dependency rows, oldest first (CF-133)."""
        ...

    async def add_step_review(self, review: WorkflowStepReview) -> None:
        """Stage one append-only human review decision (CF-134)."""
        ...

    async def list_step_reviews(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[StepReviewRecord]:
        """Return the run's decisions oldest first, tenant-scoped (CF-140).

        The read joins ``membership``/``app_user`` so the audit projection can
        answer "who" without a second query per row. A review can only exist
        for a step of the same tenant (composite foreign key), and a membership
        cannot be deleted while a review references it (``ON DELETE RESTRICT``),
        so the inner join always finds exactly one actor.
        """
        ...

    async def enqueue_retry_job(
        self,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
        *,
        available_at: datetime | None = None,
        correlation_id: str | None = None,
        request_id: str | None = None,
    ) -> None:
        """(Re)schedule the due worker job for a manual step retry.

        ``available_at=None`` means "due now" on the database clock. The
        claim compares this column against ``now()`` (CF-123), so writing the
        application clock here would leave a fresh retry unclaimable for the
        skew between the application host and PostgreSQL.
        """
        ...

    async def flush(self) -> None:
        """Flush pending inserts without ending the transaction (CF-133)."""
        ...

    async def commit(self) -> None:
        """Commit the current unit of work."""
        ...

    async def rollback(self) -> None:
        """Discard the current unit of work."""
        ...


class SqlWorkflowRuntimeRepository:
    """SQLAlchemy implementation used by the API and future workers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowRun | None:
        statement = select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id,
            WorkflowRun.id == run_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def list_runs(
        self,
        tenant_id: UUID,
        *,
        state: WorkflowRunState | None = None,
        workflow_id: UUID | None = None,
        lead_id: UUID | None = None,
        source: str | None = None,
        error_code: str | None = None,
        started_after: datetime | None = None,
        started_before: datetime | None = None,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
        limit: int = 50,
    ) -> Sequence[WorkflowRun]:
        statement = select(WorkflowRun).where(WorkflowRun.tenant_id == tenant_id)
        if state is not None:
            statement = statement.where(WorkflowRun.state == state)
        if workflow_id is not None:
            statement = statement.where(WorkflowRun.workflow_id == workflow_id)
        if lead_id is not None:
            statement = statement.where(WorkflowRun.lead_id == lead_id)
        if source == "event":
            statement = statement.where(WorkflowRun.source_event_id.is_not(None))
        elif source == "manual":
            statement = statement.where(WorkflowRun.source_event_id.is_(None))
        if error_code is not None:
            statement = statement.where(
                exists(
                    select(WorkflowStepRun.id).where(
                        WorkflowStepRun.tenant_id == tenant_id,
                        WorkflowStepRun.run_id == WorkflowRun.id,
                        WorkflowStepRun.error_code == error_code,
                    )
                )
            )
        if started_after is not None:
            statement = statement.where(WorkflowRun.started_at >= started_after)
        if started_before is not None:
            statement = statement.where(WorkflowRun.started_at <= started_before)
        if before_created_at is not None:
            if before_id is None:
                statement = statement.where(WorkflowRun.created_at < before_created_at)
            else:
                statement = statement.where(
                    or_(
                        WorkflowRun.created_at < before_created_at,
                        and_(
                            WorkflowRun.created_at == before_created_at,
                            WorkflowRun.id < before_id,
                        ),
                    )
                )
        statement = statement.order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        statement = statement.limit(limit)
        return (await self._session.execute(statement)).scalars().all()

    async def get_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowStepRun | None:
        statement = select(WorkflowStepRun).where(
            WorkflowStepRun.tenant_id == tenant_id,
            WorkflowStepRun.id == step_run_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def is_step_wait_due(self, tenant_id: UUID, step_run_id: UUID) -> bool:
        statement = select(WorkflowStepRun.due_at <= func.now()).where(
            WorkflowStepRun.tenant_id == tenant_id,
            WorkflowStepRun.id == step_run_id,
        )
        due = await self._session.scalar(statement)
        return bool(due)

    async def refresh_step(
        self,
        step_run: WorkflowStepRun,
        attribute_names: list[str],
    ) -> None:
        await self._session.refresh(step_run, attribute_names)

    async def get_step_by_node(
        self,
        tenant_id: UUID,
        run_id: UUID,
        node_id: str,
    ) -> WorkflowStepRun | None:
        statement = select(WorkflowStepRun).where(
            WorkflowStepRun.tenant_id == tenant_id,
            WorkflowStepRun.run_id == run_id,
            WorkflowStepRun.node_id == node_id,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def list_steps(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[WorkflowStepRun]:
        statement = (
            select(WorkflowStepRun)
            .where(
                WorkflowStepRun.tenant_id == tenant_id,
                WorkflowStepRun.run_id == run_id,
            )
            .order_by(WorkflowStepRun.created_at.asc(), WorkflowStepRun.id.asc())
        )
        return (await self._session.execute(statement)).scalars().all()

    async def get_active_attempt(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowStepAttempt | None:
        statement = select(WorkflowStepAttempt).where(
            WorkflowStepAttempt.tenant_id == tenant_id,
            WorkflowStepAttempt.workflow_step_run_id == step_run_id,
            WorkflowStepAttempt.state == WorkflowStepAttemptState.STARTED,
        )
        if for_update:
            statement = statement.with_for_update()
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def max_attempt_number(self, tenant_id: UUID, step_run_id: UUID) -> int:
        statement = select(func.max(WorkflowStepAttempt.attempt_number)).where(
            WorkflowStepAttempt.tenant_id == tenant_id,
            WorkflowStepAttempt.workflow_step_run_id == step_run_id,
        )
        value = (await self._session.execute(statement)).scalar_one()
        return int(value or 0)

    async def list_attempts(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> Sequence[WorkflowStepAttempt]:
        statement = (
            select(WorkflowStepAttempt)
            .where(
                WorkflowStepAttempt.tenant_id == tenant_id,
                WorkflowStepAttempt.workflow_step_run_id == step_run_id,
            )
            .order_by(WorkflowStepAttempt.attempt_number.asc())
        )
        return (await self._session.execute(statement)).scalars().all()

    async def get_version(
        self,
        tenant_id: UUID,
        version_id: UUID,
    ) -> WorkflowVersion | None:
        statement = select(WorkflowVersion).where(
            WorkflowVersion.tenant_id == tenant_id,
            WorkflowVersion.id == version_id,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def get_definition(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowDefinition | None:
        statement = select(WorkflowDefinition).where(
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.id == workflow_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def add_run(self, run: WorkflowRun) -> None:
        self._session.add(run)

    async def add_step(self, step_run: WorkflowStepRun) -> None:
        self._session.add(step_run)

    async def add_attempt(self, attempt: WorkflowStepAttempt) -> None:
        self._session.add(attempt)

    async def add_step_dependency(self, dependency: WorkflowStepDependency) -> None:
        self._session.add(dependency)

    async def add_step_review(self, review: WorkflowStepReview) -> None:
        self._session.add(review)

    async def list_step_reviews(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[StepReviewRecord]:
        statement = (
            select(
                WorkflowStepReview.id,
                WorkflowStepReview.tenant_id,
                WorkflowStepReview.run_id,
                WorkflowStepReview.step_id,
                WorkflowStepReview.actor_membership_id,
                WorkflowStepReview.decision,
                WorkflowStepReview.reason,
                WorkflowStepReview.created_at,
                User.display_name,
                User.email,
            )
            .join(
                Membership,
                and_(
                    Membership.tenant_id == WorkflowStepReview.tenant_id,
                    Membership.id == WorkflowStepReview.actor_membership_id,
                ),
            )
            .join(User, User.id == Membership.user_id)
            .where(
                WorkflowStepReview.tenant_id == tenant_id,
                WorkflowStepReview.run_id == run_id,
            )
            .order_by(
                WorkflowStepReview.created_at.asc(),
                WorkflowStepReview.id.asc(),
            )
        )
        rows = (await self._session.execute(statement)).all()
        return [
            StepReviewRecord(
                id=row.id,
                tenant_id=row.tenant_id,
                run_id=row.run_id,
                step_id=row.step_id,
                actor_membership_id=row.actor_membership_id,
                actor_label=((row.display_name or "").strip() or row.email),
                decision=row.decision,
                reason=row.reason,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def list_step_dependencies(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[WorkflowStepDependency]:
        statement = (
            select(WorkflowStepDependency)
            .where(
                WorkflowStepDependency.tenant_id == tenant_id,
                WorkflowStepDependency.run_id == run_id,
            )
            .order_by(
                WorkflowStepDependency.step_id.asc(),
                WorkflowStepDependency.depends_on_step_id.asc(),
            )
        )
        result = await self._session.scalars(statement)
        return list(result.all())

    async def enqueue_retry_job(
        self,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
        *,
        available_at: datetime | None = None,
        correlation_id: str | None = None,
        request_id: str | None = None,
    ) -> None:
        """Schedule (or reactivate) the durable execute job for the step.

        The unique ``(tenant, job_type, aggregate_id)`` key makes this
        idempotent. A terminal row is reset so a later manual retry always has
        a due job; a ``processing`` row is left alone because a worker owns it.

        Due-ness is compared against the database clock (CF-123), so the row
        is written with ``now()`` unless the caller pins ``available_at``.
        """
        due_at = due_reference(available_at)
        await self._session.execute(
            pg_insert(DurableJob)
            .values(
                tenant_id=tenant_id,
                job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                aggregate_type="workflow_step",
                aggregate_id=step_run_id,
                payload_ref=f"workflow_step:{step_run_id}",
                status=DurableJobStatus.PENDING,
                attempts=0,
                available_at=due_at,
                correlation_id=correlation_id,
                request_id=request_id,
            )
            .on_conflict_do_nothing(constraint="uq_durable_job_tenant_type_aggregate")
        )
        result = await self._session.execute(
            select(DurableJob)
            .where(
                DurableJob.tenant_id == tenant_id,
                DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                DurableJob.aggregate_id == step_run_id,
            )
            .with_for_update()
        )
        job = result.scalar_one_or_none()
        if job is None:
            raise RuntimeError("durable retry job insert did not converge")
        if job.status in (DurableJobStatus.COMPLETED, DurableJobStatus.FAILED):
            job.status = DurableJobStatus.PENDING
            job.attempts = 0
            job.available_at = due_at
            job.completed_at = None
            job.last_error_code = None
            job.lease_owner = None
            job.lease_expires_at = None
            job.correlation_id = correlation_id
            job.request_id = request_id
        await self._session.flush()

    async def flush(self) -> None:
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
