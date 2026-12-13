"""Runtime logging guards (CF-174).

These are unit tests: no database and no real dispatcher. They pin the two
behaviours the CF-170 review found missing:

* a handler exception is logged with its traceback and the same
  ``handler_error`` code the retry records -- and the log never contains the
  work's payload reference;
* every tick emits one INFO summary with the claimed/completed/retried/failed/
  lost counts.

They also pin the dispatcher's terminal-failure warning, because an outbox
event silently reaching ``failed`` is exactly the dead end ``outbox-retry``
exists to fix.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

import apps.worker.main as worker_main
from backend.shared.logging import JsonLogFormatter
from backend.workflows.runtime.dispatcher import DurableDispatcher
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.worker import (
    HandlerRegistry,
    HandlerResult,
    WorkflowWorker,
)

WORKER_LOGGER = "backend.workflows.runtime.worker"
DISPATCHER_LOGGER = "backend.workflows.runtime.dispatcher"


def _work(*, source: WorkSource = WorkSource.OUTBOX, attempts: int = 1) -> ClaimedWork:
    return ClaimedWork(
        source=source,
        id=uuid4(),
        tenant_id=uuid4(),
        attempts=attempts,
        lease_owner="worker-test",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=60),
        aggregate_type="lead_source_event",
        aggregate_id=uuid4(),
        event_type="lead.source.received",
        payload_ref="lead:secret-payload-ref",
    )


class _RaisingHandler:
    async def handle(self, work: ClaimedWork) -> HandlerResult:
        raise RuntimeError("synthetic handler bug")


class _FakeWorkDispatcher:
    """The slice of ``DurableDispatcher`` ``run_once`` uses."""

    lease_seconds = 60.0

    def __init__(self, work: ClaimedWork) -> None:
        self._work = work
        self.failed: list[tuple[str, bool]] = []

    async def claim(self, worker_id: str, *, limit: int = 10) -> list[ClaimedWork]:
        return [self._work]

    async def renew(self, work: ClaimedWork) -> datetime:
        return datetime.now(UTC) + timedelta(seconds=60)

    async def complete(self, work: ClaimedWork) -> None:  # pragma: no cover
        raise AssertionError("a raising handler must not complete")

    async def fail(
        self,
        work: ClaimedWork,
        *,
        error_code: str,
        permanent: bool = False,
    ) -> None:
        self.failed.append((error_code, permanent))


async def test_handler_exception_logs_traceback_and_error_code(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A handler bug is observable and never leaks the payload reference."""
    work = _work()
    dispatcher = _FakeWorkDispatcher(work)
    worker = WorkflowWorker(
        dispatcher=dispatcher,  # type: ignore[arg-type]
        handlers=HandlerRegistry().register_outbox("lead.source.received", _RaisingHandler()),
        worker_id="worker-test",
        heartbeat_interval=3600.0,
    )

    with caplog.at_level(logging.INFO, logger=WORKER_LOGGER):
        result = await worker.run_once(limit=10)

    assert result.retried == 1
    assert dispatcher.failed == [("handler_error", False)]
    assert "handler raised" in caplog.text
    assert "error_code=handler_error" in caplog.text
    assert f"work_id={work.id}" in caplog.text
    assert "Traceback (most recent call last)" in caplog.text
    assert "RuntimeError: synthetic handler bug" in caplog.text
    assert "secret-payload-ref" not in caplog.text


async def test_tick_emits_count_summary(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One INFO line reports the counters an operator needs."""
    work = _work()
    worker = WorkflowWorker(
        dispatcher=_FakeWorkDispatcher(work),  # type: ignore[arg-type]
        handlers=HandlerRegistry().register_outbox("lead.source.received", _RaisingHandler()),
        worker_id="worker-test",
        heartbeat_interval=3600.0,
    )

    with caplog.at_level(logging.INFO, logger=WORKER_LOGGER):
        await worker.run_once(limit=10)

    assert (
        "worker tick worker_id=worker-test claimed=1 completed=0 retried=1 failed=0 lost=0"
        in caplog.text
    )


class _RecordingQueue:
    """Minimal queue double that records the dispatcher's decision."""

    def __init__(self, *, expired: int = 0) -> None:
        self.calls: list[tuple[str, str]] = []
        self._expired = expired

    async def fail(self, work: ClaimedWork, *, error_code: str) -> None:
        self.calls.append(("fail", error_code))

    async def retry(self, work: ClaimedWork, *, error_code: str, available_at: Any) -> None:
        self.calls.append(("retry", error_code))

    async def sweep_expired(self) -> int:
        return self._expired


def _dispatcher(outbox: _RecordingQueue, jobs: _RecordingQueue) -> DurableDispatcher:
    return DurableDispatcher(
        outbox=outbox,  # type: ignore[arg-type]
        jobs=jobs,  # type: ignore[arg-type]
        max_attempts=2,
    )


async def test_terminal_failure_and_retry_are_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Both dispatcher decisions are visible with work identity and code."""
    outbox = _RecordingQueue()
    dispatcher = _dispatcher(outbox, _RecordingQueue())

    failed_work = _work(attempts=2)
    retried_work = _work(attempts=1)
    with caplog.at_level(logging.INFO, logger=DISPATCHER_LOGGER):
        await dispatcher.fail(failed_work, error_code="handler_error", permanent=True)
        await dispatcher.fail(retried_work, error_code="handler_error")

    assert outbox.calls == [("fail", "handler_error"), ("retry", "handler_error")]
    assert "work failed permanently" in caplog.text
    assert f"work_id={failed_work.id}" in caplog.text
    assert "error_code=handler_error" in caplog.text
    assert "work retry scheduled" in caplog.text
    assert "secret-payload-ref" not in caplog.text


async def test_reclaimed_leases_are_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A sweep that touched rows is reported; a quiet sweep is not."""
    outbox = _RecordingQueue(expired=2)
    jobs = _RecordingQueue(expired=1)
    dispatcher = _dispatcher(outbox, jobs)

    with caplog.at_level(logging.INFO, logger=DISPATCHER_LOGGER):
        assert await dispatcher.reclaim_expired() == 3

    assert "reclaimed expired leases count=3" in caplog.text


def test_configure_logging_honours_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """``CLIENTFLOW_LOG_LEVEL`` selects the level; an unknown value falls back."""
    # ``basicConfig`` only installs a handler once in a real process, so this
    # asserts the parsing and formatter contract without touching pytest's
    # root handlers.
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: calls.append(kwargs))

    monkeypatch.setenv("CLIENTFLOW_LOG_LEVEL", "warning")
    worker_main._configure_logging()  # noqa: SLF001 - the entrypoint contract
    assert calls[-1]["level"] == logging.WARNING
    handler = calls[-1]["handlers"][0]
    assert isinstance(handler.formatter, JsonLogFormatter)

    monkeypatch.setenv("CLIENTFLOW_LOG_LEVEL", "not-a-level")
    worker_main._configure_logging()  # noqa: SLF001
    assert calls[-1]["level"] == logging.INFO

    monkeypatch.delenv("CLIENTFLOW_LOG_LEVEL")
    worker_main._configure_logging()  # noqa: SLF001
    assert calls[-1]["level"] == logging.INFO


class _StopLoop(BaseException):
    """Escapes ``run_forever``: only ``Exception`` is caught and retried."""


class _FlakyDispatcher:
    """``claim`` raises ``failures`` times, then reports an empty tick."""

    lease_seconds = 60.0

    def __init__(self, failures: int) -> None:
        self._failures = failures
        self.claims = 0

    async def claim(self, worker_id: str, *, limit: int = 10) -> list[ClaimedWork]:
        self.claims += 1
        if self.claims <= self._failures:
            raise RuntimeError("database temporarily unavailable")
        return []


async def test_run_forever_survives_transient_tick_failures(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CF-178/M7: a failed tick is logged, backs off, and the loop continues."""
    dispatcher = _FlakyDispatcher(failures=2)
    worker = WorkflowWorker(
        dispatcher=dispatcher,  # type: ignore[arg-type]
        handlers=HandlerRegistry(),
        worker_id="worker-test",
    )
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)
        if len(delays) == 3:
            raise _StopLoop

    monkeypatch.setattr("backend.workflows.runtime.worker.asyncio.sleep", fake_sleep)

    with caplog.at_level(logging.INFO, logger=WORKER_LOGGER), pytest.raises(_StopLoop):
        await worker.run_forever(limit=10, idle_seconds=0.5)

    # Two failures, then one empty tick; the third sleep ends the loop.
    assert dispatcher.claims == 3
    assert delays == [0.5, 1.0, 0.5], "failure backoff grows and resets on success"
    assert caplog.text.count("worker tick failed") == 2
    assert "RuntimeError: database temporarily unavailable" in caplog.text
