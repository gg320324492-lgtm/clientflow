"""Stuck-run report command (CF-138).

CF-132, CF-133 and CF-134 each found a run that could no longer advance, and
each was found by a hand-written probe. :func:`find_stuck_runs` turns the
property into an executable invariant, but until this module it was only
called from tests. This command exposes the same check to an operator.

The command is deliberately **read-only**. It reports runs that are
non-terminal yet have no queued dispatch, no schedulable step, no due wait, no
pending review and no live job. It never repairs a run, never changes a state
and never writes a table; the invariant's own module owns the judgment.

Exit codes are chosen so cron and monitoring can use the command directly:

* ``0`` — every non-terminal run has a path forward;
* ``1`` — at least one stuck run was found;
* ``2`` — the database could not be reached or queried. No report is printed,
  because an empty list would look like a healthy tenant.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.workflows.runtime.invariants import StuckRun, find_stuck_runs
from backend.workflows.runtime.models import WorkflowRun


@dataclass(frozen=True, slots=True)
class StuckRunEntry:
    """One stuck run, tagged with the tenant it belongs to."""

    tenant_id: UUID
    run_id: UUID
    run_state: str
    step_states: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StuckRunReport:
    """The complete result of one scan."""

    tenant_count: int
    stuck_run_count: int
    runs: tuple[StuckRunEntry, ...]

    def to_dict(self) -> dict[str, object]:
        """Render the report as JSON-friendly data."""
        return {
            "tenant_count": self.tenant_count,
            "stuck_run_count": self.stuck_run_count,
            "stuck_runs": [
                {
                    "tenant_id": str(entry.tenant_id),
                    "run_id": str(entry.run_id),
                    "run_state": entry.run_state,
                    "step_states": list(entry.step_states),
                }
                for entry in self.runs
            ],
        }


async def find_stuck_runs_for_tenants(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID | None = None,
    limit: int = 200,
) -> StuckRunReport:
    """Scan tenants that own workflow runs and return every stuck run.

    With ``tenant_id`` set, only that tenant is scanned even if it has no runs.
    Without it, the tenant list comes from ``workflow_run`` itself, and every
    :func:`find_stuck_runs` call is still scoped by ``tenant_id`` so one
    tenant's runs can never appear under another's id.
    """
    async with session_factory() as session:
        if tenant_id is not None:
            tenant_ids = [tenant_id]
        else:
            tenant_ids = sorted(
                set((await session.scalars(select(WorkflowRun.tenant_id).distinct())).all()),
                key=str,
            )

        entries: list[StuckRunEntry] = []
        for current_tenant_id in tenant_ids:
            stuck: list[StuckRun] = await find_stuck_runs(
                session,
                current_tenant_id,
                limit=limit,
            )
            entries.extend(
                StuckRunEntry(
                    tenant_id=current_tenant_id,
                    run_id=item.run_id,
                    run_state=item.state.value,
                    step_states=item.step_states,
                )
                for item in stuck
            )

    return StuckRunReport(
        tenant_count=len(tenant_ids),
        stuck_run_count=len(entries),
        runs=tuple(entries),
    )


def build_stuck_runs_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker stuck-runs",
        description="Report non-terminal workflow runs that cannot advance.",
    )
    parser.add_argument(
        "--tenant-id",
        type=UUID,
        default=None,
        help="Scan only this tenant instead of every tenant with workflow runs.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=200,
        help="Maximum number of non-terminal runs to inspect per tenant.",
    )
    return parser


async def stuck_runs_main(
    args: argparse.Namespace,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Execute the stuck-run report against the configured database."""
    engine: AsyncEngine | None = None
    try:
        if session_factory is None:
            settings = Settings()
            engine = create_database_engine(settings.database_url)
            session_factory = create_session_factory(engine)

        report = await find_stuck_runs_for_tenants(
            session_factory,
            tenant_id=args.tenant_id,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - a CLI must translate any failure to exit 2
        print(f"stuck-runs failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            with contextlib.suppress(Exception):
                await engine.dispose()

    print(json.dumps(report.to_dict(), indent=2))
    return 1 if report.stuck_run_count else 0
