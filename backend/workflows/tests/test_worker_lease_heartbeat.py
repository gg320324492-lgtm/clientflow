"""Unit checks for the worker's execution-time lease heartbeat (CF-172).

CF-170 H1: ``run_once`` claims a batch and runs handlers serially, so later
rows can outlive the lease taken at claim time. The worker now renews before
executing and keeps a heartbeat running while a handler runs; these tests pin
that behaviour against an in-memory dispatcher, no database required.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend.workflows.runtime.leasing import ClaimedWork, LeaseLostError, WorkSource
from backend.workflows.runtime.worker import (
    HandlerRegistry,
    HandlerResult,
    WorkflowWorker,
)


def _work() -> ClaimedWork:
    return ClaimedWork(
        source=WorkSource.OUTBOX,
        id=uuid4(),
        tenant_id=uuid4(),
        attempts=1,
        lease_owner="worker-a",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=60),
        event_type="lead.source.received",
    )


class FakeDispatcher:
    """Records renew/complete/fail traffic; can lose the lease on demand.

    ``fail_renew_after`` makes the Nth subsequent ``renew`` raise
    ``LeaseLostError`` (``0`` = the very first renew already fails).
    """

    def __init__(
        self,
        *,
        lease_seconds: float = 60.0,
        fail_renew_after: int | None = None,
    ) -> None:
        self.lease_seconds = lease_seconds
        self.renew_calls = 0
        self.completed: list[ClaimedWork] = []
        self.failed: list[tuple[ClaimedWork, str]] = []
        self.retried: list[tuple[ClaimedWork, str]] = []
        self.claimed_work: list[ClaimedWork] = []
        self._fail_renew_after = fail_renew_after

    async def claim(self, worker_id: str, *, limit: int = 10) -> list[ClaimedWork]:
        return self.claimed_work[:limit]

    async def renew(self, work: ClaimedWork) -> datetime:
        self.renew_calls += 1
        if self._fail_renew_after is not None and self.renew_calls > self._fail_renew_after:
            raise LeaseLostError(work.id)
        return work.lease_expires_at

    async def complete(self, work: ClaimedWork) -> None:
        self.completed.append(work)

    async def fail(
        self,
        work: ClaimedWork,
        *,
        error_code: str,
        permanent: bool = False,
    ) -> None:
        if permanent:
            self.failed.append((work, error_code))
        else:
            self.retried.append((work, error_code))


def _worker(
    dispatcher: FakeDispatcher,
    handler: object,
    *,
    heartbeat_interval: float = 0.02,
) -> WorkflowWorker:
    if not dispatcher.claimed_work:
        dispatcher.claimed_work = [_work()]
    registry = HandlerRegistry().register_outbox("lead.source.received", handler)  # type: ignore[arg-type]
    return WorkflowWorker(
        dispatcher=dispatcher,  # type: ignore[arg-type]
        handlers=registry,
        worker_id="worker-a",
        heartbeat_interval=heartbeat_interval,
    )


async def test_heartbeat_renews_while_slow_handler_runs() -> None:
    """A handler that outlives the lease interval sees at least one renew."""
    dispatcher = FakeDispatcher()

    class SlowHandler:
        def __init__(self) -> None:
            self.renews_during_handle = 0

        async def handle(self, work: ClaimedWork) -> HandlerResult:
            before = dispatcher.renew_calls
            await asyncio.sleep(0.08)
            self.renews_during_handle = dispatcher.renew_calls - before
            return HandlerResult.succeeded()

    handler = SlowHandler()
    result = await _worker(dispatcher, handler).run_once()

    assert result.completed == 1
    assert result.lost_leases == 0
    # One renew before execution plus at least one heartbeat during it.
    assert handler.renews_during_handle >= 1
    assert len(dispatcher.completed) == 1


async def test_fast_handler_runs_without_extra_heartbeat() -> None:
    """A handler that never suspends finishes before the first beat fires."""
    dispatcher = FakeDispatcher()

    class InstantHandler:
        async def handle(self, work: ClaimedWork) -> HandlerResult:
            return HandlerResult.succeeded()

    result = await _worker(dispatcher, InstantHandler()).run_once()

    assert result.completed == 1
    assert dispatcher.renew_calls == 1  # only the pre-execution renew


async def test_heartbeat_lease_loss_skips_complete_and_fail() -> None:
    """When the heartbeat loses the lease the result is dropped, not applied."""
    dispatcher = FakeDispatcher(fail_renew_after=1)  # pre-renew ok, beats fail

    class SlowHandler:
        async def handle(self, work: ClaimedWork) -> HandlerResult:
            await asyncio.sleep(0.08)
            return HandlerResult.succeeded()

    result = await _worker(dispatcher, SlowHandler()).run_once()

    assert result.completed == 0
    assert result.lost_leases == 1
    assert dispatcher.completed == []
    assert dispatcher.failed == []
    assert dispatcher.retried == []


async def test_pre_execution_renew_loss_skips_handler() -> None:
    """A lease already lost before execution never reaches the handler."""
    dispatcher = FakeDispatcher(fail_renew_after=0)
    handled: list[ClaimedWork] = []

    class RecordingHandler:
        async def handle(self, work: ClaimedWork) -> HandlerResult:
            handled.append(work)
            return HandlerResult.succeeded()

    work = _work()
    dispatcher.claimed_work = [work]
    result = await _worker(dispatcher, RecordingHandler()).run_once()

    assert result.claimed == 1
    assert result.lost_leases == 1
    assert result.completed == 0
    assert handled == []
    assert dispatcher.completed == []


async def test_heartbeat_task_is_cancelled_after_handler_ends() -> None:
    """No heartbeat survives the tick: renew traffic stops once run_once returns."""
    dispatcher = FakeDispatcher()

    class SlowHandler:
        async def handle(self, work: ClaimedWork) -> HandlerResult:
            await asyncio.sleep(0.08)
            return HandlerResult.succeeded()

    worker = _worker(dispatcher, SlowHandler(), heartbeat_interval=0.02)
    result = await worker.run_once()
    assert result.completed == 1

    calls_after_tick = dispatcher.renew_calls
    await asyncio.sleep(0.1)  # several heartbeat intervals would have fired
    assert dispatcher.renew_calls == calls_after_tick


async def test_handler_exception_still_completes_the_lease_path() -> None:
    """A handler bug is retried as before; the heartbeat cleanup must not break it."""
    dispatcher = FakeDispatcher()

    class BrokenHandler:
        async def handle(self, work: ClaimedWork) -> HandlerResult:
            raise RuntimeError("handler bug")

    result = await _worker(dispatcher, BrokenHandler()).run_once()

    assert result.retried == 1
    assert len(dispatcher.retried) == 1
    assert dispatcher.retried[0][1] == "handler_error"


async def test_handler_exception_after_heartbeat_loss_counts_lost() -> None:
    """A handler bug must not resurrect a lost lease: no fail, no complete."""
    dispatcher = FakeDispatcher(fail_renew_after=1)  # pre-renew ok, beats fail

    class SlowBrokenHandler:
        async def handle(self, work: ClaimedWork) -> HandlerResult:
            await asyncio.sleep(0.08)  # the heartbeat loses the lease during this
            raise RuntimeError("handler bug")

    result = await _worker(dispatcher, SlowBrokenHandler()).run_once()

    assert result.lost_leases == 1
    assert result.retried == 0
    assert result.completed == 0
    assert dispatcher.completed == []
    assert dispatcher.failed == []
    assert dispatcher.retried == []
