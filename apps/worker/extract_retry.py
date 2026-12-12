"""Extract-retry command for permanently failed extraction jobs (CF-151).

This command is a thin CLI wrapper over
:func:`backend.leads.qualification.recovery.retry_failed_extraction_jobs`,
which CF-156 moved into the backend so the lead detail retry endpoint can
share the same recovery logic. The command itself only rewrites
``durable_job`` rows; execution belongs to the worker.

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
from backend.leads.qualification.recovery import retry_failed_extraction_jobs
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)


async def extract_retry_main(
    args: argparse.Namespace,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Execute the extract-retry command against the configured database."""
    engine: AsyncEngine | None = None
    try:
        if session_factory is None:
            settings = Settings()
            engine = create_database_engine(settings.database_url)
            session_factory = create_session_factory(engine)

        report = await retry_failed_extraction_jobs(
            session_factory,
            apply=bool(args.apply),
            tenant_id=args.tenant_id,
            lead_id=args.lead_id,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - a CLI must translate any failure to exit 2
        print(f"extract-retry failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            with contextlib.suppress(Exception):
                await engine.dispose()

    print(json.dumps(report.to_dict(), indent=2))
    return 0


def build_extract_retry_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker extract-retry",
        description=(
            "Re-enqueue permanently failed lead extraction jobs so the worker "
            "can extract them (CF-151)."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Report eligible jobs without changing data (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Reset eligible failed jobs to pending and let the worker extract.",
    )
    parser.add_argument("--tenant-id", type=UUID, default=None, help="Only scan one tenant.")
    parser.add_argument("--lead-id", type=UUID, default=None, help="Only scan one lead.")
    parser.add_argument("--limit", type=int, default=200, help="Maximum jobs to scan.")
    return parser
