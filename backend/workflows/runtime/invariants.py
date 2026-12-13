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
* it has a ``pending`` step with no terminal job — the scheduler enqueues it
  once its graph predecessors are satisfied (an unsatisfied predecessor is
  itself one of these states, so the chain terminates at a startable step);
* it has a ``pending``, ``retryable_failed`` or ``running`` step with a live
  (pending/processing) durable job — a worker owns it or will claim it;
* it has a ``waiting`` step with a ``due_at`` — the scheduler wakes it;
* it has a ``needs_review`` step — a human decision resolves it.

CF-173 tightened the job condition. CF-170 (H2) found the chain break where a
``running`` step's job was terminalised to ``FAILED`` after the attempt budget
was exhausted: the scheduler never re-enqueues a running step and a ``FAILED``
job blocks a re-enqueue, so only a live job means a worker owns the work. The
same alignment fixes the M4 false negative: a ``retryable_failed`` (or
``pending``) step whose execute job is ``FAILED`` has no automatic path — the
scheduler neither retries that state nor can it enqueue past a blocking job —
so the run is reported instead of being shown as healthy. A manual retry (or
the CF-173 ``repair-step-jobs`` command) is the recovery; the invariant's job
is to make the break visible.

Anything else is stuck: no sweep and no automatic recovery can move it.

This is deliberately read-only. It reports; it never repairs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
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

    # ``aggregate_id`` is nullable; only a step id can make a step live. The
    # execute-job filter matches the scheduler's blocking check (CF-173): a
    # ``FAILED`` execute job blocks a re-enqueue, so a step whose only job is
    # terminal has no automatic path even when its state looks schedulable.
    step_ids = [step.id for steps in steps_by_run.values() for step in steps]
    execute_jobs = select(DurableJob.aggregate_id, DurableJob.status).where(
        DurableJob.tenant_id == tenant_id,
        DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP),
        DurableJob.aggregate_id.in_(step_ids),
    )
    live_job_aggregates: set[UUID] = set()
    failed_job_aggregates: set[UUID] = set()
    for aggregate_id, status in (await session.execute(execute_jobs)).all():
        if status in _LIVE_JOB_STATUSES:
            live_job_aggregates.add(aggregate_id)
        elif status is DurableJobStatus.FAILED:
            failed_job_aggregates.add(aggregate_id)

    stuck: list[StuckRun] = []
    for run in runs:
        steps = steps_by_run[run.id]
        if _has_path_forward(run, steps, live_job_aggregates, failed_job_aggregates):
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
    failed_job_aggregates: set[UUID],
) -> bool:
    if run.state is WorkflowRunState.QUEUED:
        # The scheduler materialises the dispatch job for any queued run.
        return True
    for step in steps:
        if step.state is WorkflowStepRunState.PENDING:
            # The scheduler enqueues a pending step unless a terminal job
            # blocks it (CF-173). No job row at all is still schedulable.
            if step.id not in failed_job_aggregates or step.id in live_job_aggregates:
                return True
        elif step.state is WorkflowStepRunState.RETRYABLE_FAILED:
            # Only a live job makes an automatic retry real (CF-170 M4);
            # otherwise the manual retry is the only way forward.
            if step.id in live_job_aggregates:
                return True
        elif step.state is WorkflowStepRunState.RUNNING:
            # A running step without a live job is the CF-170 H2 chain break.
            if step.id in live_job_aggregates:
                return True
        elif (
            step.state is WorkflowStepRunState.WAITING
            and step.due_at is not None
            or step.state is WorkflowStepRunState.NEEDS_REVIEW
        ):
            return True
    return False
