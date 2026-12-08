"""Minimal durable worker for the PostgreSQL-only runtime (CF-042).

A tick claims due work, resolves a handler from a registry, runs it and reports
the outcome under the same lease. The shipped handlers only advance the CF-041
run/step state-machine skeleton:

* ``lead.source.received`` verifies the accepted source event still exists;
* ``workflow_run.dispatch`` moves a queued run to ``running``;
* ``workflow_step.execute`` opens the next attempt for a pending step;
* ``workflow.step.wait_until`` wakes a due ``waiting`` step to ``running``.

No handler calls a provider, sends email, invokes AI or performs any external
side effect. A provider operation that timed out stays ``outcome_unknown`` in
the CF-034 ledger because nothing here resubmits it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.domain.models import LeadSourceEvent
from backend.leads.intake.outbox import OutboxAggregateType, OutboxEventType
from backend.workflows.runtime.dispatcher import DurableDispatcher
from backend.workflows.runtime.errors import (
    WorkflowRunNotFoundError,
    WorkflowRuntimeError,
    WorkflowStepRunNotFoundError,
)
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import (
    ClaimedWork,
    LeaseLostError,
    WorkSource,
    utc_now,
)
from backend.workflows.runtime.models import WorkflowRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.state_machine import (
    ATTEMPT_STARTABLE_STEP_STATES,
    TERMINAL_RUN_STATES,
)

SessionFactory = async_sessionmaker[AsyncSession]


class HandlerOutcome(StrEnum):
    """What the worker should do with the claimed row."""

    SUCCEEDED = "succeeded"
    RETRY = "retry"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class HandlerResult:
    """A handler's lease outcome. Never carries payload data."""

    outcome: HandlerOutcome
    error_code: str | None = None

    @classmethod
    def succeeded(cls) -> HandlerResult:
        return cls(HandlerOutcome.SUCCEEDED)

    @classmethod
    def retry(cls, error_code: str) -> HandlerResult:
        return cls(HandlerOutcome.RETRY, error_code=error_code)

    @classmethod
    def failed(cls, error_code: str) -> HandlerResult:
        return cls(HandlerOutcome.FAILED, error_code=error_code)


class WorkHandler(Protocol):
    """One handler per outbox event type or durable job type."""

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        """Process one claimed row. Must not exceed the lease silently."""
        ...


class HandlerRegistry:
    """Routes claimed work to a handler by event/job type."""

    def __init__(self) -> None:
        self._outbox: dict[str, WorkHandler] = {}
        self._jobs: dict[str, WorkHandler] = {}

    def register_outbox(self, event_type: str, handler: WorkHandler) -> HandlerRegistry:
        self._outbox[event_type] = handler
        return self

    def register_job(self, job_type: str, handler: WorkHandler) -> HandlerRegistry:
        self._jobs[job_type] = handler
        return self

    def resolve(self, work: ClaimedWork) -> WorkHandler | None:
        if work.source is WorkSource.OUTBOX:
            return self._outbox.get(work.event_type or "")
        return self._jobs.get(work.job_type or "")


class LeadSourceOutboxHandler:
    """Confirms the accepted source event is still durable; no side effect."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        if work.aggregate_type != str(OutboxAggregateType.LEAD_SOURCE_EVENT):
            return HandlerResult.failed("unsupported_aggregate_type")
        if work.aggregate_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            event_id = await session.scalar(
                select(LeadSourceEvent.id).where(
                    LeadSourceEvent.tenant_id == work.tenant_id,
                    LeadSourceEvent.id == work.aggregate_id,
                )
            )
        if event_id is None:
            return HandlerResult.failed("source_event_missing")
        return HandlerResult.succeeded()


class WorkflowRunDispatchHandler:
    """Advance one queued run to ``running`` through the CF-041 service."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        run_id = work.aggregate_id
        if run_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
            try:
                run = await service.get_run(work.tenant_id, run_id)
            except WorkflowRunNotFoundError:
                return HandlerResult.failed("run_missing")
            if run.state in TERMINAL_RUN_STATES or run.state is not WorkflowRunState.QUEUED:
                # Already advanced or no longer dispatchable: idempotent no-op.
                return HandlerResult.succeeded()
            try:
                await service.transition_run(work.tenant_id, run_id, WorkflowRunState.RUNNING)
            except WorkflowRuntimeError:
                return HandlerResult.failed("run_transition_rejected")
        return HandlerResult.succeeded()


class WorkflowStepExecuteHandler:
    """Open the next attempt for a pending step; execute no node."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        step_id = work.aggregate_id
        if step_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
            try:
                step = await service.get_step(work.tenant_id, step_id)
            except WorkflowStepRunNotFoundError:
                return HandlerResult.failed("step_missing")
            if step.state not in ATTEMPT_STARTABLE_STEP_STATES:
                # Running or terminal work is not retried blindly.
                return HandlerResult.succeeded()
            try:
                await service.begin_step_attempt(work.tenant_id, step_id)
            except WorkflowRuntimeError:
                return HandlerResult.failed("step_transition_rejected")
        return HandlerResult.succeeded()


class WorkflowStepWaitUntilHandler:
    """Wake a due ``waiting`` step; execute no node."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        step_id = work.aggregate_id
        if step_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
            try:
                await service.resume_waiting_step(work.tenant_id, step_id)
            except WorkflowStepRunNotFoundError:
                return HandlerResult.failed("step_missing")
            except WorkflowRuntimeError:
                return HandlerResult.failed("step_transition_rejected")
        return HandlerResult.succeeded()


def build_default_handlers(session_factory: SessionFactory) -> HandlerRegistry:
    """The handlers this card ships. No provider port is registered."""
    return (
        HandlerRegistry()
        .register_outbox(
            str(OutboxEventType.LEAD_SOURCE_RECEIVED),
            LeadSourceOutboxHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.DISPATCH_WORKFLOW_RUN),
            WorkflowRunDispatchHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.EXECUTE_WORKFLOW_STEP),
            WorkflowStepExecuteHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.WAIT_WORKFLOW_STEP),
            WorkflowStepWaitUntilHandler(session_factory),
        )
    )


@dataclass(frozen=True, slots=True)
class TickResult:
    """Summary of one worker tick."""

    worker_id: str
    claimed: int = 0
    completed: int = 0
    retried: int = 0
    failed: int = 0
    lost_leases: int = 0


class WorkflowWorker:
    """One durable worker identity; the process entrypoint calls ``run_once``."""

    def __init__(
        self,
        *,
        dispatcher: DurableDispatcher,
        handlers: HandlerRegistry,
        worker_id: str,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if not worker_id:
            raise ValueError("worker_id is required")
        self._dispatcher = dispatcher
        self._handlers = handlers
        self._worker_id = worker_id
        self._clock = clock

    @property
    def worker_id(self) -> str:
        return self._worker_id

    async def run_once(self, *, limit: int = 10) -> TickResult:
        """Claim and process at most ``limit`` due rows."""
        claimed = await self._dispatcher.claim(self._worker_id, limit=limit)
        completed = retried = failed = lost = 0
        for work in claimed:
            handler = self._handlers.resolve(work)
            if handler is None:
                result = HandlerResult.failed("unsupported_work_type")
            else:
                try:
                    result = await handler.handle(work)
                except LeaseLostError:
                    lost += 1
                    continue
                except Exception:  # noqa: BLE001 - a handler bug must not kill the tick
                    result = HandlerResult.retry("handler_error")
            try:
                if result.outcome is HandlerOutcome.SUCCEEDED:
                    await self._dispatcher.complete(work)
                    completed += 1
                elif result.outcome is HandlerOutcome.RETRY:
                    await self._dispatcher.fail(
                        work, error_code=result.error_code or "handler_retry"
                    )
                    retried += 1
                else:
                    await self._dispatcher.fail(
                        work,
                        error_code=result.error_code or "handler_failed",
                        permanent=True,
                    )
                    failed += 1
            except LeaseLostError:
                lost += 1
        return TickResult(
            worker_id=self._worker_id,
            claimed=len(claimed),
            completed=completed,
            retried=retried,
            failed=failed,
            lost_leases=lost,
        )

    async def run_forever(self, *, limit: int = 10, idle_seconds: float = 5.0) -> None:
        """Loop ticks until cancelled. Used only by an explicit process entrypoint."""
        while True:
            result = await self.run_once(limit=limit)
            if result.claimed == 0:
                await asyncio.sleep(idle_seconds)


__all__ = [
    "HandlerOutcome",
    "HandlerRegistry",
    "HandlerResult",
    "LeadSourceOutboxHandler",
    "TickResult",
    "WorkHandler",
    "WorkflowRunDispatchHandler",
    "WorkflowStepExecuteHandler",
    "WorkflowStepWaitUntilHandler",
    "WorkflowWorker",
    "build_default_handlers",
]
