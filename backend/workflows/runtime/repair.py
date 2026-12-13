"""Broken-chain repair: running steps whose durable job is terminal (CF-173).

CF-170 (H2) found the chain break: a worker commits ``begin_step_attempt``
(step → ``running``, attempt → ``started``) and then dies, or its
``finish_step_attempt`` keeps failing until the job exhausts the dispatcher's
attempt budget. The job is terminalised to ``FAILED`` while the step stays
``running``:

* the scheduler only materialises jobs for ``pending`` steps, and a ``FAILED``
  job blocks a re-enqueue anyway, so nothing reschedules the step;
* the manual retry refuses the step because it is not ``retryable_failed``;
* the run stays ``running`` forever. The only escape was editing the database.

This module owns the recovery so an operator command (``repair-step-jobs``)
and future callers share one implementation. It reports and repairs; it never
executes a node, never calls a provider and never touches a ledger row.

Scan rule (read-only)
---------------------
A candidate is a ``running`` step of a non-terminal run whose execute job is
missing or ``FAILED`` — that is, no worker owns the step and none ever will.
A running step whose job is ``pending``/``processing`` is live work and is
never touched; a terminal step is immutable and never touched.

Repair rule
-----------
* an open attempt exists → close it with :meth:`finish_step_attempt`, which
  also settles the run in the same transaction:
  - the job's last error classifies as permanent → ``permanently_failed``
    (the branch is cut and the run settles from its steps);
  - anything else (job error unknown, or the job row is gone) →
    ``retryable_failed`` with ``transient.step_job_orphaned`` so the normal
    manual retry accepts the step and re-enqueues the job;
* no open attempt exists → ``needs_manual_intervention``. This shape is the
  CF-111B wait wake-up (a step woken to ``running`` without an attempt);
  repairing it would guess at the right outcome, so it is reported only.

Idempotency
-----------
The repair goes through the state machine under the run/step row locks, so a
second ``--apply`` (or a concurrent one) finds nothing left to repair: a
repaired step is no longer ``running`` and drops out of the scan. A repair
that loses a race raises through :class:`WorkflowRuntimeError` and is counted
as failed, never as repaired.

Safety
------
The ledger is deliberately not consulted here. A step whose external
operation is unresolved must not retry — and the retry service re-checks
every precondition on the server, so a ``retryable_failed`` repair cannot
turn into a blind re-fire. The repair only restores a state the retry policy
can judge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.workflows.operations.classification import classify_error_code
from backend.workflows.operations.models import OperationErrorClass
from backend.workflows.runtime.errors import WorkflowRuntimeError
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.state_machine import TERMINAL_RUN_STATES

#: Error code recorded on a step whose job was lost before the attempt could
#: close. The ``transient.`` prefix keeps :func:`classify_error_code` on
#: ``TRANSIENT`` so the manual retry accepts the step afterwards.
STEP_JOB_ORPHANED_ERROR_CODE = "transient.step_job_orphaned"

#: Actions a candidate can receive.
ACTION_RETRYABLE_FAILED = "retryable_failed"
ACTION_PERMANENTLY_FAILED = "permanently_failed"
ACTION_NEEDS_MANUAL_INTERVENTION = "needs_manual_intervention"

#: Runtime node-level error codes that are permanent by construction. They
#: name a graph, config or registry mismatch, so no retry can ever fix them.
_NODE_LEVEL_PERMANENT_ERROR_CODES = frozenset(
    {
        "node_config_invalid",
        "node_executor_not_implemented",
        "node_not_in_graph",
    }
)


@dataclass(frozen=True, slots=True)
class RepairCandidate:
    """One broken chain, with the action a repair would take."""

    tenant_id: UUID
    run_id: UUID
    step_run_id: UUID
    node_id: str
    job_id: UUID | None
    job_status: str | None
    last_error_code: str | None
    action: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class RepairReport:
    """The complete result of one repair pass."""

    dry_run: bool
    scanned: int
    candidates: tuple[RepairCandidate, ...] = ()
    repaired: int = 0
    failed: int = 0
    failures: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        """Render the report as JSON-friendly data."""
        return {
            "dry_run": self.dry_run,
            "scanned": self.scanned,
            "repaired": self.repaired,
            "failed": self.failed,
            "candidates": [
                {
                    "tenant_id": str(item.tenant_id),
                    "run_id": str(item.run_id),
                    "step_run_id": str(item.step_run_id),
                    "node_id": item.node_id,
                    "job_id": str(item.job_id) if item.job_id is not None else None,
                    "job_status": item.job_status,
                    "last_error_code": item.last_error_code,
                    "action": item.action,
                    "detail": item.detail,
                }
                for item in self.candidates
            ],
            "failures": list(self.failures),
        }


async def find_repairable_steps(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID | None = None,
    limit: int = 200,
) -> tuple[RepairCandidate, ...]:
    """Scan for running steps no worker will ever pick up again.

    Read-only. Every candidate names the action the repair would take; the
    caller decides whether to apply it.
    """
    async with session_factory() as session:
        return await _scan(session, tenant_id=tenant_id, limit=limit)


async def repair_step_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    apply: bool = False,
    tenant_id: UUID | None = None,
    limit: int = 200,
) -> RepairReport:
    """Report and optionally repair broken running-step chains.

    Without ``apply`` this is a scan. With ``apply`` every repairable
    candidate is closed through the runtime service, one transaction per
    step; a failure on one step never blocks the others.
    """
    async with session_factory() as session:
        candidates = await _scan(session, tenant_id=tenant_id, limit=limit)
    if not apply:
        return RepairReport(dry_run=True, scanned=len(candidates), candidates=candidates)

    repaired = 0
    failed = 0
    failures: list[str] = []
    for candidate in candidates:
        if candidate.action == ACTION_NEEDS_MANUAL_INTERVENTION:
            continue
        outcome = (
            WorkflowStepRunState.PERMANENTLY_FAILED
            if candidate.action == ACTION_PERMANENTLY_FAILED
            else WorkflowStepRunState.RETRYABLE_FAILED
        )
        error_code = (
            candidate.last_error_code
            if candidate.action == ACTION_PERMANENTLY_FAILED
            else STEP_JOB_ORPHANED_ERROR_CODE
        )
        try:
            async with session_factory() as session:
                service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
                await service.finish_step_attempt(
                    candidate.tenant_id,
                    candidate.step_run_id,
                    outcome=outcome,
                    error_code=error_code,
                )
        except WorkflowRuntimeError as error:
            # A concurrent repair or worker moved the step first; report it
            # instead of pretending this pass repaired it.
            failed += 1
            failures.append(f"step {candidate.step_run_id}: {error}")
            continue
        repaired += 1
    return RepairReport(
        dry_run=False,
        scanned=len(candidates),
        candidates=candidates,
        repaired=repaired,
        failed=failed,
        failures=tuple(failures),
    )


async def _scan(
    session: AsyncSession,
    *,
    tenant_id: UUID | None,
    limit: int,
) -> tuple[RepairCandidate, ...]:
    """Find running steps of non-terminal runs whose execute job is terminal."""
    stmt = (
        select(WorkflowStepRun, WorkflowRun, DurableJob)
        .join(
            WorkflowRun,
            (WorkflowRun.tenant_id == WorkflowStepRun.tenant_id)
            & (WorkflowRun.id == WorkflowStepRun.run_id),
        )
        .outerjoin(
            DurableJob,
            (DurableJob.tenant_id == WorkflowStepRun.tenant_id)
            & (DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP))
            & (DurableJob.aggregate_id == WorkflowStepRun.id),
        )
        .where(
            WorkflowRun.state.notin_(TERMINAL_RUN_STATES),
            WorkflowStepRun.state == WorkflowStepRunState.RUNNING,
            (DurableJob.id.is_(None)) | (DurableJob.status == DurableJobStatus.FAILED),
        )
        .order_by(WorkflowStepRun.created_at.asc(), WorkflowStepRun.id.asc())
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(WorkflowStepRun.tenant_id == tenant_id)

    rows = (await session.execute(stmt)).all()
    candidates: list[RepairCandidate] = []
    for step, run, durable_job in rows:
        has_attempt = await session.scalar(
            select(
                exists().where(
                    WorkflowStepAttempt.tenant_id == step.tenant_id,
                    WorkflowStepAttempt.workflow_step_run_id == step.id,
                    WorkflowStepAttempt.state == WorkflowStepAttemptState.STARTED,
                )
            )
        )
        if has_attempt:
            action = _action_for_job(durable_job)
            detail = (
                "Open attempt with a terminal job; the repair closes the "
                "attempt and settles the run."
            )
        else:
            action = ACTION_NEEDS_MANUAL_INTERVENTION
            detail = (
                "Running step without an open attempt (the CF-111B wake-up "
                "shape); no safe automatic repair."
            )
        candidates.append(
            RepairCandidate(
                tenant_id=step.tenant_id,
                run_id=run.id,
                step_run_id=step.id,
                node_id=step.node_id,
                job_id=durable_job.id if durable_job is not None else None,
                job_status=durable_job.status.value if durable_job is not None else None,
                last_error_code=durable_job.last_error_code if durable_job is not None else None,
                action=action,
                detail=detail,
            )
        )
    return tuple(candidates)


def _action_for_job(job: DurableJob | None) -> str:
    """Decide the close-out from the job's terminal error, if any.

    A missing job row is treated like an unknown job error: the attempt is
    still open, so no side effect was confirmed by this path and the
    conservative-but-recoverable outcome is ``retryable_failed``. A job whose
    last error classifies as permanent closes the step the same way its
    handler would have. The runtime's own node-level codes
    (``node_config_invalid``, ``node_not_in_graph``,
    ``node_executor_not_implemented``) are permanent by construction: they
    come from a graph or registry mismatch no retry can fix.
    """
    if job is not None and (
        classify_error_code(job.last_error_code) is OperationErrorClass.PERMANENT
        or job.last_error_code in _NODE_LEVEL_PERMANENT_ERROR_CODES
    ):
        return ACTION_PERMANENTLY_FAILED
    return ACTION_RETRYABLE_FAILED


__all__ = [
    "ACTION_NEEDS_MANUAL_INTERVENTION",
    "ACTION_PERMANENTLY_FAILED",
    "ACTION_RETRYABLE_FAILED",
    "RepairCandidate",
    "RepairReport",
    "STEP_JOB_ORPHANED_ERROR_CODE",
    "find_repairable_steps",
    "repair_step_jobs",
]
