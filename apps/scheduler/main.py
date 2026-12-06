"""Scheduler CLI for the PostgreSQL-only runtime (CF-042).

Usage::

    python -m apps.scheduler.main run-once
    python -m apps.scheduler.main run-once --forever --interval-seconds 30

One tick recovers expired leases and materialises due run/step jobs. It never
executes workflow work and never calls a provider. ``--forever`` is an explicit
opt-in for a deployment process supervisor; this card deploys nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.settings import Settings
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
) -> tuple[DueJobScheduler, RecoverySweeper]:
    """Construct the scheduler and recovery sweeper for a session factory."""
    jobs = DurableJobQueue(session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=jobs,
    )
    return (
        DueJobScheduler(session_factory, jobs=jobs),
        RecoverySweeper(dispatcher),
    )


async def _tick(scheduler: DueJobScheduler, recovery: RecoverySweeper) -> dict[str, object]:
    recovered = await recovery.sweep()
    swept = await scheduler.sweep()
    return {
        "recovered": asdict(recovered),
        "scheduled": asdict(swept),
    }


async def _run(args: argparse.Namespace) -> int:
    settings = Settings()
    engine = create_database_engine(settings.database_url)
    try:
        scheduler, recovery = build_scheduler(create_session_factory(engine))
        if not args.forever:
            print(json.dumps(await _tick(scheduler, recovery)))
            return 0
        while True:
            print(json.dumps(await _tick(scheduler, recovery)))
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
