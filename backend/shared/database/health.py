"""Readiness probing without coupling the API to a concrete database handle."""

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


class ReadinessProbe(Protocol):
    """A dependency check used by ``GET /health/ready``."""

    async def check(self) -> None:
        """Return normally when the dependency is usable; raise otherwise."""
        ...


class DatabaseProbe:
    """Verify that the database accepts a trivial query."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def check(self) -> None:
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
