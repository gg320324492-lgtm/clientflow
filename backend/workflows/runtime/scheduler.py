"""Due-job scheduler for the PostgreSQL-only runtime (CF-042).

The scheduler does not execute work. It materialises durable job rows for
workflow state that has no live job row, using ``available_at`` as the due
timestamp. A worker later claims the row under a lease. Because every decision
is read from PostgreSQL, a scheduler restart between reads changes nothing:
the next sweep sees the same committed state.

Deliberate limits:

* a terminal run or step gets no job;
* a ``waiting`` step is materialised only once ``due_at <= now``; a wait that
  is not due (or has no ``due_at``) is skipped;
* a ``retryable_failed`` run or step is not retried automatically -- retry
  policy stays with the runtime service, so a blind retry cannot happen;
* no external operation is enqueued here, so an ``outcome_unknown`` provider
  operation is never re-fired by the scheduler.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from backend.shared.database.clock import Timestamp, due_reference
from backend.workflows.runtime.dispatcher import DurableJobQueue
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.leasing import utc_now
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepDependency,
    WorkflowStepRun,
    WorkflowStepRunState,
)

SessionFactory = async_sessionmaker[AsyncSession]

PENDING_STEP_STATES = (WorkflowStepRunState.PENDING,)

#: Predecessor states that satisfy a graph dependency (CF-133).
SATISFIED_STEP_STATES = (WorkflowStepRunState.SUCCEEDED, WorkflowStepRunState.SKIPPED)


@dataclass(frozen=True, slots=True)
class SweepResult:
    """How many due jobs a scheduler sweep materialised."""

    run_jobs: int = 0
    step_jobs: int = 0

    @property
    def total(self) -> int:
        return self.run_jobs + self.step_jobs


@dataclass(frozen=True, slots=True)
class _DueJob:
    tenant_id: UUID
    job_type: str
    aggregate_type: str
    aggregate_id: UUID
    payload_ref: str
    correlation_id: str | None = None
    request_id: str | None = None

    async def enqueue(self, jobs: DurableJobQueue, available_at: Timestamp) -> None:
        await jobs.enqueue(
            tenant_id=self.tenant_id,
            job_type=self.job_type,
            aggregate_type=self.aggregate_type,
            aggregate_id=self.aggregate_id,
            payload_ref=self.payload_ref,
            available_at=available_at,
            correlation_id=self.correlation_id,
            request_id=self.request_id,
            reactivate=True,
        )


#: A live or terminally failed job blocks a scheduler re-enqueue. A completed
#: job does not: the aggregate may legally need a new attempt (for example a
#: step reset to pending by the runtime service).
_BLOCKING_JOB_STATUSES = (
    DurableJobStatus.PENDING,
    DurableJobStatus.PROCESSING,
    DurableJobStatus.FAILED,
)


class DueJobScheduler:
    """Materialises durable jobs for due workflow state."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        jobs: DurableJobQueue,
        clock: Callable[[], datetime] = utc_now,
        batch_size: int = 100,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = jobs
        # Retained for API compatibility; CF-123 makes the database clock
        # authoritative for written ``available_at`` unless ``now`` is pinned.
        self._clock = clock
        self._batch_size = batch_size

    async def sweep(self, *, now: datetime | None = None) -> SweepResult:
        """Enqueue due run and step jobs once per scheduler tick.

        The written ``available_at`` uses the same clock as the later claim
        comparison: the database clock when ``now`` is omitted.
        """
        available_at = due_reference(now)
        run_jobs = await self._enqueue_due_runs(available_at)
        step_jobs = await self._enqueue_due_steps(available_at)
        return SweepResult(run_jobs=run_jobs, step_jobs=step_jobs)

    async def _enqueue_due_runs(self, available_at: Timestamp) -> int:
        async with self._session_factory() as session:
            job_exists = exists(
                select(DurableJob.id).where(
                    DurableJob.tenant_id == WorkflowRun.tenant_id,
                    DurableJob.job_type == str(DurableJobType.DISPATCH_WORKFLOW_RUN),
                    DurableJob.aggregate_id == WorkflowRun.id,
                    DurableJob.status.in_(_BLOCKING_JOB_STATUSES),
                )
            )
            stmt = (
                select(WorkflowRun)
                .where(
                    WorkflowRun.state == WorkflowRunState.QUEUED,
                    ~job_exists,
                )
                .order_by(WorkflowRun.created_at, WorkflowRun.id)
                .limit(self._batch_size)
            )
            runs = list((await session.scalars(stmt)).all())
            materialised = [
                _DueJob(
                    tenant_id=run.tenant_id,
                    job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
                    aggregate_type="workflow_run",
                    aggregate_id=run.id,
                    payload_ref=f"workflow_run:{run.id}",
                    correlation_id=run.correlation_id,
                    request_id=run.request_id,
                )
                for run in runs
            ]
        for item in materialised:
            await item.enqueue(self._jobs, available_at)
        return len(materialised)

    async def _enqueue_due_steps(self, available_at: Timestamp) -> int:
        startable = await self._enqueue_startable_steps(available_at)
        due_waits = await self._enqueue_due_waits(available_at)
        return startable + due_waits

    async def _enqueue_startable_steps(self, available_at: Timestamp) -> int:
        async with self._session_factory() as session:
            job_exists = exists(
                select(DurableJob.id).where(
                    DurableJob.tenant_id == WorkflowStepRun.tenant_id,
                    DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                    DurableJob.aggregate_id == WorkflowStepRun.id,
                    DurableJob.status.in_(_BLOCKING_JOB_STATUSES),
                )
            )
            # A step may start only inside a running run (CF-133). Without the
            # run-state condition a settled or cancelled run's leftover pending
            # steps kept being enqueued and executed.
            run_is_running = exists(
                select(WorkflowRun.id).where(
                    WorkflowRun.tenant_id == WorkflowStepRun.tenant_id,
                    WorkflowRun.id == WorkflowStepRun.run_id,
                    WorkflowRun.state == WorkflowRunState.RUNNING,
                )
            )
            # ...and only when every graph predecessor already succeeded or was
            # skipped. A pending or retryable_failed predecessor keeps the
            # successor waiting; a failed one turns it into ``skipped`` through
            # the service, so it leaves this query.
            predecessor_state = aliased(WorkflowStepRun)
            has_unsatisfied_predecessor = exists(
                select(WorkflowStepDependency.step_id)
                .join(
                    predecessor_state,
                    and_(
                        predecessor_state.tenant_id == WorkflowStepDependency.tenant_id,
                        predecessor_state.run_id == WorkflowStepDependency.run_id,
                        predecessor_state.id == WorkflowStepDependency.depends_on_step_id,
                    ),
                )
                .where(
                    WorkflowStepDependency.tenant_id == WorkflowStepRun.tenant_id,
                    WorkflowStepDependency.run_id == WorkflowStepRun.run_id,
                    WorkflowStepDependency.step_id == WorkflowStepRun.id,
                    predecessor_state.state.notin_(SATISFIED_STEP_STATES),
                )
            )
            stmt = (
                select(WorkflowStepRun)
                .where(
                    WorkflowStepRun.state.in_(PENDING_STEP_STATES),
                    ~job_exists,
                    run_is_running,
                    ~has_unsatisfied_predecessor,
                )
                .order_by(WorkflowStepRun.created_at, WorkflowStepRun.id)
                .limit(self._batch_size)
            )
            steps = list((await session.scalars(stmt)).all())
            materialised = [
                _DueJob(
                    tenant_id=step.tenant_id,
                    job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                    aggregate_type="workflow_step",
                    aggregate_id=step.id,
                    payload_ref=f"workflow_step:{step.id}",
                )
                for step in steps
            ]
        for item in materialised:
            await item.enqueue(self._jobs, available_at)
        return len(materialised)

    async def _enqueue_due_waits(self, available_at: Timestamp) -> int:
        """Materialise wake-ups only for waits whose ``due_at`` has passed.

        ``due_at <= available_at`` keeps the comparison on the same clock that
        wrote the due time. A waiting step whose ``due_at`` is in the future
        (or ``NULL``) is skipped, and an existing pending/processing/failed
        wait job blocks a duplicate materialisation.
        """
        async with self._session_factory() as session:
            job_exists = exists(
                select(DurableJob.id).where(
                    DurableJob.tenant_id == WorkflowStepRun.tenant_id,
                    DurableJob.job_type == str(DurableJobType.WAIT_WORKFLOW_STEP),
                    DurableJob.aggregate_id == WorkflowStepRun.id,
                    DurableJob.status.in_(_BLOCKING_JOB_STATUSES),
                )
            )
            stmt = (
                select(WorkflowStepRun)
                .where(
                    WorkflowStepRun.state == WorkflowStepRunState.WAITING,
                    WorkflowStepRun.due_at.is_not(None),
                    WorkflowStepRun.due_at <= available_at,
                    ~job_exists,
                )
                .order_by(WorkflowStepRun.due_at, WorkflowStepRun.id)
                .limit(self._batch_size)
            )
            steps = list((await session.scalars(stmt)).all())
            materialised = [
                _DueJob(
                    tenant_id=step.tenant_id,
                    job_type=str(DurableJobType.WAIT_WORKFLOW_STEP),
                    aggregate_type="workflow_step",
                    aggregate_id=step.id,
                    payload_ref=f"workflow_step:{step.id}",
                )
                for step in steps
            ]
        for item in materialised:
            await item.enqueue(self._jobs, available_at)
        return len(materialised)
