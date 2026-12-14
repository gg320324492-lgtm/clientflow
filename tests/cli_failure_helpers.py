"""Shared assertions for worker recovery CLI failure paths.

The extract-retry, outbox-retry and stuck-runs commands all promise the same
failure contract: an unreachable database exits 2 and prints no report, so a
dependency outage is never disguised as an empty result. Each suite keeps its
own test entry point, but the setup and assertions live here once.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Port 1 is never listening, so every connection attempt fails immediately.
UNREACHABLE_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@127.0.0.1:1/clientflow_test"
)


async def assert_cli_exits_two_without_a_report(
    invoke: Callable[[async_sessionmaker[AsyncSession]], Awaitable[int]],
    capsys: pytest.CaptureFixture[str],
    *,
    command_name: str,
) -> None:
    """Run ``invoke`` against an unreachable database and assert the contract."""
    engine = create_async_engine(UNREACHABLE_DATABASE_URL, poolclass=NullPool)
    try:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        code = await invoke(session_factory)
    finally:
        await engine.dispose()

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert f"{command_name} failed" in captured.err
