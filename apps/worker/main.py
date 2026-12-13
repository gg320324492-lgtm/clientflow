"""Worker CLI for the PostgreSQL-only dispatcher (CF-042).

Usage::

    python -m apps.worker.main run-once --limit 10
    python -m apps.worker.main run-once --worker-id worker-a --limit 5
    python -m apps.worker.main soft-delete --dry-run
    python -m apps.worker.main soft-delete --apply
    python -m apps.worker.main purge --dry-run
    python -m apps.worker.main purge --apply
    python -m apps.worker.main stuck-runs
    python -m apps.worker.main stuck-runs --tenant-id <uuid> --limit 500
    python -m apps.worker.main extract-retry --dry-run
    python -m apps.worker.main extract-retry --apply --tenant-id <uuid>
    python -m apps.worker.main outbox-retry --dry-run
    python -m apps.worker.main outbox-retry --apply --tenant-id <uuid>
    python -m apps.worker.main repair-step-jobs --dry-run
    python -m apps.worker.main repair-step-jobs --apply --tenant-id <uuid>

``run-once`` is the default and exits after one tick, which keeps CI and local
verification offline. ``--forever`` is an explicit opt-in and is intended for a
deployment process supervisor; this card does not deploy anything.

``soft-delete`` (OD-05d) marks rows past their retention period with
``deleted_at``; ``purge`` (OD-05b) physically deletes rows whose grace period
has passed. Both are deliberately separate CLI commands rather than
``DurableJobType`` members: the durable job runtime exists for workflow work,
and maintenance must not be mixed into it. The scheduler process invokes the
same commands through :mod:`apps.scheduler.maintenance` on their configured
cadence (OD-05e); these subcommands remain for dry runs and manual recovery.

``extract-retry`` (CF-151) re-enqueues permanently failed
``lead.qualification.extract`` jobs so the worker can extract leads that
arrived before ``AI_PROVIDER`` was configured. ``repair-step-jobs`` (CF-173)
closes steps stranded in ``running`` by a lost worker so the retry machinery
can act on them again. Both are maintenance commands for the same reason:
they only rewrite rows the runtime owns, and the recovery itself is performed
by the normal state machine and worker tick.

``outbox-retry`` (CF-174) covers the other dead end: a failed outbox event
whose handler never enqueued an extraction job. It only resets safe rows to
``pending``; the dispatcher tick performs the replay.

Runtime logging is configured here so every command shares one format. Set
``CLIENTFLOW_LOG_LEVEL`` (default ``INFO``) to raise or lower it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from dataclasses import asdict
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from apps.worker.extract_retry import build_extract_retry_parser, extract_retry_main
from apps.worker.outbox_retry import build_outbox_retry_parser, outbox_retry_main
from apps.worker.purge import build_purge_parser, purge_main
from apps.worker.repair_step_jobs import build_repair_step_jobs_parser, repair_step_jobs_main
from apps.worker.soft_delete import build_soft_delete_parser, soft_delete_main
from apps.worker.stuck_runs import build_stuck_runs_parser, stuck_runs_main
from backend.leads.qualification.factory import build_ai_gateway
from backend.leads.qualification.gateway import AiGateway
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.worker import WorkflowWorker, build_default_handlers


def build_worker(
    worker_id: str,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    gateway: AiGateway | None = None,
) -> WorkflowWorker:
    """Construct a worker against an existing session factory.

    ``gateway`` comes from the configured AI provider (CF-147). ``None`` means
    extraction is unconfigured: the extraction handler fails those jobs
    permanently instead of writing a fabricated result.
    """
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=DurableJobQueue(session_factory),
    )
    return WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(session_factory, gateway=gateway),
        worker_id=worker_id,
    )


def _default_worker_id() -> str:
    return f"worker-{os.getpid()}-{uuid4().hex[:8]}"


#: One line per record so a process supervisor can keep stdout machine-readable.
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def _configure_logging() -> None:
    """Configure stdlib logging for every worker command (CF-174).

    ``basicConfig`` only installs the root handler once, so an embedding
    process (tests, a supervisor with its own handlers) keeps its setup.
    """
    level_name = os.environ.get("CLIENTFLOW_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(level=level, format=_LOG_FORMAT)


async def _run(args: argparse.Namespace) -> int:
    settings = Settings()
    engine = create_database_engine(settings.database_url)
    try:
        worker = build_worker(
            args.worker_id or _default_worker_id(),
            create_session_factory(engine),
            gateway=build_ai_gateway(settings.ai_provider),
        )
        if args.forever:
            await worker.run_forever(limit=args.limit, idle_seconds=args.idle_seconds)
            return 0
        result = await worker.run_once(limit=args.limit)
        print(json.dumps(asdict(result), default=str))
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "soft-delete":
        return asyncio.run(soft_delete_main(build_soft_delete_parser().parse_args(arguments[1:])))
    if arguments and arguments[0] == "purge":
        return asyncio.run(purge_main(build_purge_parser().parse_args(arguments[1:])))
    if arguments and arguments[0] == "stuck-runs":
        return asyncio.run(stuck_runs_main(build_stuck_runs_parser().parse_args(arguments[1:])))
    if arguments and arguments[0] == "extract-retry":
        return asyncio.run(
            extract_retry_main(build_extract_retry_parser().parse_args(arguments[1:]))
        )
    if arguments and arguments[0] == "outbox-retry":
        return asyncio.run(outbox_retry_main(build_outbox_retry_parser().parse_args(arguments[1:])))
    if arguments and arguments[0] == "repair-step-jobs":
        return asyncio.run(
            repair_step_jobs_main(build_repair_step_jobs_parser().parse_args(arguments[1:]))
        )
    parser = argparse.ArgumentParser(prog="clientflow-worker")
    parser.add_argument("command", nargs="?", choices=["run-once"], default="run-once")
    parser.add_argument("--worker-id", default=None)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--forever", action="store_true")
    parser.add_argument("--idle-seconds", type=float, default=5.0)
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
