"""Database fixtures for the CF-060 communication schema tests (synthetic data).

Each test runs in a throw-away ``communication_test`` schema on the local
Compose PostgreSQL instance. The schema is created from the same declarative
metadata as production and then receives the append-only triggers, so the
immutability tests exercise the real database guard. Tests skip when no
database is reachable, matching the identity and lead suites.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

import backend.communication.models  # noqa: F401  (registers communication tables)
import backend.communication.outbound.models  # noqa: F401  (registers outbound pause)
import backend.identity.models  # noqa: F401  (registers identity tables)
from backend.communication.models import APPEND_ONLY_TRIGGER_SQL
from backend.communication.outbound.models import OUTBOUND_APPEND_ONLY_TRIGGER_SQL
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    TenantStatus,
    User,
    UserStatus,
)
from backend.shared.database.base import Base
from backend.shared.database.urls import database_url_from_environment

SCHEMA_NAME = "communication_test"


@dataclass(frozen=True, slots=True)
class TenantFixture:
    """One tenant plus an active owner membership in it."""

    tenant_id: UUID
    membership_id: UUID


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Yield a session bound to a fresh schema with all tables and triggers."""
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
            for statement in APPEND_ONLY_TRIGGER_SQL:
                await connection.execute(text(statement))
            for statement in OUTBOUND_APPEND_ONLY_TRIGGER_SQL:
                await connection.execute(text(statement))
        async with AsyncSession(engine, expire_on_commit=False) as db_session:
            yield db_session
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()


@pytest.fixture
async def tenants(session: AsyncSession) -> tuple[TenantFixture, TenantFixture]:
    """Create two isolated tenants, each with one active owner membership."""
    user = User(email=f"communication-{uuid4().hex}@example.test", status=UserStatus.ACTIVE)
    session.add(user)
    await session.flush()

    fixtures: list[TenantFixture] = []
    for index in range(2):
        tenant = Tenant(
            name=f"Communication Tenant {index}",
            slug=f"communication-{uuid4().hex[:12]}",
            status=TenantStatus.ACTIVE,
        )
        session.add(tenant)
        await session.flush()
        membership = Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=MembershipRole.OWNER,
            status=MembershipStatus.ACTIVE,
        )
        session.add(membership)
        await session.flush()
        fixtures.append(TenantFixture(tenant_id=tenant.id, membership_id=membership.id))

    await session.commit()
    return fixtures[0], fixtures[1]
