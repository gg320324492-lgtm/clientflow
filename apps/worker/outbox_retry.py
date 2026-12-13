"""Outbox-retry command for permanently failed outbox events (CF-174).

This command is a thin CLI wrapper over
:func:`backend.leads.intake.outbox_recovery.retry_failed_outbox_events`, which
resets safe failed rows to ``pending`` so the next dispatcher tick re-runs
their handler. It never invokes a handler and never deletes a row.

Exit codes follow the other maintenance commands:

* ``0`` -- scan completed (dry run or everything processed);
* ``2`` -- the database could not be reached. No report is printed, because
  an empty report would look like a healthy workspace.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from backend.leads.intake.outbox_recovery import retry_failed_outbox_events
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)


async def outbox_retry_main(
    args: argparse.Namespace,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Execute the outbox-retry command against the configured database."""
    engine: AsyncEngine | None = None
    try:
        if session_factory is None:
            settings = Settings()
            engine = create_database_engine(settings.database_url)
            session_factory = create_session_factory(engine)

        report = await retry_failed_outbox_events(
            session_factory,
            apply=bool(args.apply),
            tenant_id=args.tenant_id,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - a CLI must translate any failure to exit 2
        print(f"outbox-retry failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            with contextlib.suppress(Exception):
                await engine.dispose()

    print(json.dumps(report.to_dict(), indent=2))
    return 0


def build_outbox_retry_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker outbox-retry",
        description=(
            "Re-drive safe failed outbox events so the dispatcher can process them again (CF-174)."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Report eligible events without changing data (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Reset safe failed events to pending for the next dispatcher tick.",
    )
    parser.add_argument("--tenant-id", type=UUID, default=None, help="Only scan one tenant.")
    parser.add_argument("--limit", type=int, default=200, help="Maximum events to scan.")
    return parser
