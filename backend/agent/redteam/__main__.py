"""Command-line entry point for the CF-083 assistant red-team suite.

Usage::

    python -m backend.agent.redteam [--json PATH]

The command creates a throw-away PostgreSQL schema, seeds two real tenants and
runs every built-in case. It exits ``1`` when any security property is broken,
``2`` when PostgreSQL is unreachable.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.agent.redteam.cases import BUILTIN_ASSISTANT_CASES
from backend.agent.redteam.harness import PostgresRedteamHarness
from backend.agent.redteam.runner import run_suite
from backend.shared.database.base import Base
from backend.shared.database.urls import database_url_from_environment

SCHEMA_NAME = "agent_redteam"


async def _run(json_path: Path | None) -> int:
    url = database_url_from_environment()
    admin_engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA_NAME}" CASCADE'))
            await connection.execute(text(f'CREATE SCHEMA "{SCHEMA_NAME}"'))
    except Exception as error:  # noqa: BLE001 - CLI reports the dependency failure
        print(f"PostgreSQL is not reachable: {error}")
        await admin_engine.dispose()
        return 2

    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA_NAME}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        harness = await PostgresRedteamHarness.create(factory)
        try:
            report = await run_suite(harness, BUILTIN_ASSISTANT_CASES)
        finally:
            await harness.aclose()
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA_NAME}" CASCADE'))
        await admin_engine.dispose()

    payload = report.as_dict()
    rendered = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
    print(rendered)
    if json_path is not None:
        await asyncio.to_thread(
            json_path.write_text, rendered + "\n", encoding="utf-8", newline="\n"
        )
    return 0 if report.passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="CF-083 assistant red-team suite")
    parser.add_argument("--json", type=Path, default=None, help="archive the report as JSON")
    arguments = parser.parse_args()
    return asyncio.run(_run(arguments.json))


if __name__ == "__main__":
    raise SystemExit(main())
