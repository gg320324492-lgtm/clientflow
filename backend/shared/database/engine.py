"""Async SQLAlchemy engine construction."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def create_database_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    """Create the process-wide async engine.

    Connections are opened lazily, so constructing an engine never talks to the
    database. ``pool_pre_ping`` discards connections that died underneath us.
    """
    return create_async_engine(database_url, echo=echo, pool_pre_ping=True)
