"""Scheduler CLI for the PostgreSQL-only runtime (CF-042, OD-05e).

Usage::

    python -m apps.scheduler.main run-once
    python -m apps.scheduler.main run-once --forever --interval-seconds 30

One tick recovers expired leases, materialises due run/step jobs and runs any
retention maintenance task whose schedule is due. It never executes workflow
work and never calls a provider. ``--forever`` is an explicit opt-in for a
deployment process supervisor; this card deploys nothing.

Retention maintenance (OD-05e) runs ``soft-delete --apply`` and ``purge
--apply`` on their own cadences, recorded in ``retention_maintenance_schedule``.
A failed maintenance run makes a one-shot ``run-once`` exit non-zero; the
``--forever`` loop keeps serving workflow scheduling and logs the failure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from apps.scheduler.maintenance import (
    MaintenanceOutcome,
    MaintenanceScheduler,
    failed_outcomes,
)
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.recovery import RecoverySweeper
from backend.workflows.runtime.scheduler import DueJobScheduler


def build_scheduler(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[DueJobScheduler, RecoverySweeper, MaintenanceScheduler]:
    """Construct the workflow scheduler, recovery sweeper and retention runner."""
    jobs = DurableJobQueue(session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=jobs,
    )
    return (
        DueJobScheduler(session_factory, jobs=jobs),
        RecoverySweeper(dispatcher),
        MaintenanceScheduler(session_factory),
    )


async def _tick(
    scheduler: DueJobScheduler,
    recovery: RecoverySweeper,
    maintenance: MaintenanceScheduler,
) -> tuple[dict[str, object], list[MaintenanceOutcome]]:
    recovered = await recovery.sweep()
    swept = await scheduler.sweep()
    outcomes: list[MaintenanceOutcome] = await maintenance.run_due()
    payload: dict[str, object] = {
        "recovered": asdict(recovered),
        "scheduled": asdict(swept),
        "maintenance": [outcome.to_dict() for outcome in outcomes],
    }
    return payload, outcomes


async def _run(args: argparse.Namespace) -> int:
    settings = Settings()
    engine = create_database_engine(settings.database_url)
    try:
        scheduler, recovery, maintenance = build_scheduler(create_session_factory(engine))
        if not args.forever:
            payload, outcomes = await _tick(scheduler, recovery, maintenance)
            print(json.dumps(payload))
            # A one-shot run is how an operator (or a monitor) probes the
            # scheduler. A failed retention run must be observable as a
            # non-zero exit code, not only as a row in the database.
            return 1 if failed_outcomes(outcomes) else 0
        while True:
            payload, _ = await _tick(scheduler, recovery, maintenance)
            print(json.dumps(payload))
            await asyncio.sleep(args.interval_seconds)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="clientflow-scheduler")
    parser.add_argument("command", nargs="?", choices=["run-once"], default="run-once")
    parser.add_argument("--forever", action="store_true")
    parser.add_argument("--interval-seconds", type=float, default=30.0)
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
