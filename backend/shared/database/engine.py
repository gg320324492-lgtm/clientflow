"""Async SQLAlchemy engine and session-factory construction."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_database_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    """Create the process-wide async engine.

    Connections are opened lazily, so constructing an engine never talks to the
    database. ``pool_pre_ping`` discards connections that died underneath us.
    """
    return create_async_engine(database_url, echo=echo, pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the request-scoped session factory.

    ``expire_on_commit=False`` keeps snapshot values readable after a service
    commits and avoids hidden lazy loads in async request handlers.
    """
    return async_sessionmaker(engine, expire_on_commit=False)
