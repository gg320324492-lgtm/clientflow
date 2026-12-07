"""Database fixtures for the CF-020 lead schema tests (synthetic data only).

Each test runs in a throw-away ``leads_test`` schema on the local Compose
PostgreSQL instance. Tests skip when no database is reachable, matching the
identity suite.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.qualification.models  # noqa: F401  (registers lead_extraction_result)
import backend.leads.qualification.routing_models  # noqa: F401  (registers lead_routing_decision)
import backend.leads.review.models  # noqa: F401  (registers lead_review_resolution)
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

SCHEMA_NAME = "leads_test"


@dataclass(frozen=True, slots=True)
class TenantFixture:
    """One tenant plus an active membership in it."""

    tenant_id: UUID
    membership_id: UUID


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Yield a session bound to a fresh schema with all tables."""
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


@pytest.fixture
async def tenants(session: AsyncSession) -> tuple[TenantFixture, TenantFixture]:
    """Create two isolated tenants, each with one active user membership."""
    user = User(email=f"leads-{uuid4().hex}@example.test", status=UserStatus.ACTIVE)
    session.add(user)
    await session.flush()

    fixtures: list[TenantFixture] = []
    for index in range(2):
        tenant = Tenant(
            name=f"Synthetic Tenant {index}",
            slug=f"leads-{uuid4().hex[:12]}",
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


@pytest.fixture
def session_factory(session: AsyncSession) -> async_sessionmaker[AsyncSession]:
    """Allow helpers to open a sibling session against the same engine."""
    return async_sessionmaker(session.bind, expire_on_commit=False)
