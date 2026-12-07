"""Database fixtures for workflow pause integration tests (CF-113).

A throw-away schema is built from the declarative metadata. Only the SQL
repository paths are exercised here; the rest of this directory uses in-memory
fakes. Tests skip when PostgreSQL is unreachable, matching the other suites.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.definitions.models  # noqa: F401  (registers definition)
import backend.workflows.operations.models  # noqa: F401  (registers external_operation)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers workflow_run)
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

SCHEMA_NAME = "workflow_pause_test"


@dataclass(frozen=True, slots=True)
class TenantFixture:
    tenant_id: UUID
    membership_id: UUID


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Yield a session bound to a fresh schema with all registered tables."""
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
async def tenant(session: AsyncSession) -> TenantFixture:
    """Create one tenant with an active owner membership."""
    user = User(email=f"pause-{uuid4().hex}@example.test", status=UserStatus.ACTIVE)
    session.add(user)
    await session.flush()
    organization = Tenant(
        name="Pause Tenant",
        slug=f"pause-{uuid4().hex[:12]}",
        status=TenantStatus.ACTIVE,
    )
    session.add(organization)
    await session.flush()
    membership = Membership(
        tenant_id=organization.id,
        user_id=user.id,
        role=MembershipRole.OWNER,
        status=MembershipStatus.ACTIVE,
    )
    session.add(membership)
    await session.commit()
    return TenantFixture(tenant_id=organization.id, membership_id=membership.id)
