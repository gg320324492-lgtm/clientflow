"""Executable invariant: every non-terminal run has a way forward (CF-134).

CF-132 established that a run must not stay ``running`` once all its steps are
terminal. CF-133 found that a run whose last live branch was cut stayed
``running`` forever. CF-134 found that a retried step was claimed and discarded,
and that ``needs_review`` had no entry or exit at all. Each of those was a run
with no path forward, and none of them was visible until someone wrote a probe.

This module turns the shared property into a check a test or an operator can
run: enumerate the tenant's non-terminal runs and report every one whose state
admits no next step.

A run has a path forward when any of these holds:

* it is ``queued`` — the scheduler materialises its dispatch job;
* it has a ``pending`` or ``retryable_failed`` step — the scheduler enqueues it
  once its graph predecessors are satisfied (an unsatisfied predecessor is
  itself one of these states, so the chain terminates at a startable step);
* it has a ``waiting`` step with a ``due_at`` — the scheduler wakes it;
* it has a ``needs_review`` step — a human decision resolves it;
* it has a ``running`` step with a live (pending/processing) durable job — a
  worker owns it.

Anything else is stuck: no sweep and no operator action can move it.

This is deliberately read-only. It reports; it never repairs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.state_machine import TERMINAL_RUN_STATES

#: Run states that still admit a next step.
NON_TERMINAL_RUN_STATES: tuple[WorkflowRunState, ...] = tuple(
    state for state in WorkflowRunState if state not in TERMINAL_RUN_STATES
)

#: Steps the scheduler may still enqueue.
_SCHEDULABLE_STEP_STATES = (
    WorkflowStepRunState.PENDING,
    WorkflowStepRunState.RETRYABLE_FAILED,
)

#: A job in one of these states means a worker owns (or will own) the work.
_LIVE_JOB_STATUSES = (DurableJobStatus.PENDING, DurableJobStatus.PROCESSING)


@dataclass(frozen=True, slots=True)
class StuckRun:
    """A non-terminal run with no way forward."""

    run_id: UUID
    state: WorkflowRunState
    step_states: tuple[str, ...]

    @property
    def summary(self) -> str:
        return f"run {self.run_id} is {self.state.value} with steps {self.step_states}"


async def find_stuck_runs(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    limit: int = 200,
) -> list[StuckRun]:
    """Return the tenant's non-terminal runs that cannot advance.

    Read-only. The caller decides whether a stuck run is an alert (a test
    assertion) or an operator report.
    """
    runs = list(
        (
            await session.scalars(
                select(WorkflowRun)
                .where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.state.in_(NON_TERMINAL_RUN_STATES),
                )
                .order_by(WorkflowRun.created_at.asc(), WorkflowRun.id.asc())
                .limit(limit)
            )
        ).all()
    )
    if not runs:
        return []

    run_ids = [run.id for run in runs]
    steps_by_run: dict[UUID, list[WorkflowStepRun]] = {run_id: [] for run_id in run_ids}
    for step in (
        await session.scalars(
            select(WorkflowStepRun).where(
                WorkflowStepRun.tenant_id == tenant_id,
                WorkflowStepRun.run_id.in_(run_ids),
            )
        )
    ).all():
        steps_by_run[step.run_id].append(step)

    # ``aggregate_id`` is nullable; only a step id can make a step live.
    live_job_aggregates: set[UUID] = {
        aggregate_id
        for aggregate_id in (
            await session.scalars(
                select(DurableJob.aggregate_id).where(
                    DurableJob.tenant_id == tenant_id,
                    DurableJob.status.in_(_LIVE_JOB_STATUSES),
                    DurableJob.aggregate_id.in_(
                        [step.id for steps in steps_by_run.values() for step in steps]
                    ),
                )
            )
        ).all()
        if aggregate_id is not None
    }

    stuck: list[StuckRun] = []
    for run in runs:
        steps = steps_by_run[run.id]
        if _has_path_forward(run, steps, live_job_aggregates):
            continue
        stuck.append(
            StuckRun(
                run_id=run.id,
                state=run.state,
                step_states=tuple(sorted(step.state.value for step in steps)),
            )
        )
    return stuck


def _has_path_forward(
    run: WorkflowRun,
    steps: Sequence[WorkflowStepRun],
    live_job_aggregates: set[UUID],
) -> bool:
    if run.state is WorkflowRunState.QUEUED:
        # The scheduler materialises the dispatch job for any queued run.
        return True
    for step in steps:
        if step.state in _SCHEDULABLE_STEP_STATES:
            return True
        if step.state is WorkflowStepRunState.WAITING and step.due_at is not None:
            return True
        if step.state is WorkflowStepRunState.NEEDS_REVIEW:
            return True
        if step.state is WorkflowStepRunState.RUNNING and step.id in live_job_aggregates:
            return True
    return False
