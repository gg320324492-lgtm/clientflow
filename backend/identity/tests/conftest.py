"""Database fixtures for identity schema tests (synthetic data only).

Each test runs against a throw-away ``identity_test`` schema on the local
Compose PostgreSQL instance, so the developer database is never touched.
Tests skip when no database is reachable, matching the existing suite.
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers tables on the metadata)
from backend.shared.database.base import Base
from backend.shared.database.urls import database_url_from_environment

SCHEMA_NAME = "identity_test"


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Yield a session bound to a fresh schema with all identity tables."""
    url = database_url_from_environment()
    admin_engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
            await connection.execute(text(f"CREATE SCHEMA {SCHEMA_NAME}"))
    except Exception:
        await admin_engine.dispose()
        pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA_NAME}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as db_session:
            yield db_session
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()
