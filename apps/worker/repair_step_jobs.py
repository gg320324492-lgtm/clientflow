"""Repair command for broken running-step chains (CF-173).

The command is a thin CLI wrapper over
:func:`backend.workflows.runtime.repair.repair_step_jobs`. It restores steps
stranded in ``running`` by a lost worker (CF-170 H2) to a state the normal
retry machinery can act on; the recovery itself stays with the state machine.

Exit codes follow the other maintenance commands:

* ``0`` — scan completed (dry run or nothing failed during the repair);
* ``2`` — the database could not be reached. No report is printed, because an
  empty report would look like a healthy workspace.

Note the asymmetry with ``stuck-runs``: a broken chain is *not* reported with
exit code 1, because the command repairs it on ``--apply``; a per-step repair
failure is visible in the JSON report (``failed`` / ``failures``) instead.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.workflows.runtime.repair import repair_step_jobs


async def repair_step_jobs_main(
    args: argparse.Namespace,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Execute the repair command against the configured database."""
    engine: AsyncEngine | None = None
    try:
        if session_factory is None:
            settings = Settings()
            engine = create_database_engine(settings.database_url)
            session_factory = create_session_factory(engine)

        report = await repair_step_jobs(
            session_factory,
            apply=bool(args.apply),
            tenant_id=args.tenant_id,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - a CLI must translate any failure to exit 2
        print(f"repair-step-jobs failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            with contextlib.suppress(Exception):
                await engine.dispose()

    print(json.dumps(report.to_dict(), indent=2))
    return 0


def build_repair_step_jobs_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker repair-step-jobs",
        description=(
            "Close steps stranded in running by a lost worker so the retry "
            "machinery can act on them again (CF-173)."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Report repairable steps without changing data (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Close each repairable step through the runtime state machine.",
    )
    parser.add_argument("--tenant-id", type=UUID, default=None, help="Only scan one tenant.")
    parser.add_argument("--limit", type=int, default=200, help="Maximum steps to scan.")
    return parser
