"""Database fixtures for follow-up stop tests (synthetic data only).

Each test runs in a throw-away ``workflow_stop_test`` schema in the local
Compose PostgreSQL instance. The schema is built from the declarative
metadata, so the model and the migration are compared against the same
metadata by ``alembic check`` separately. Tests skip when no database is
reachable, matching the other integration suites.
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
import backend.leads.domain.models  # noqa: F401  (registers lead/activity)
import backend.workflows.definitions.models  # noqa: F401  (registers definition)
import backend.workflows.runtime.models  # noqa: F401  (registers workflow_run)
import backend.workflows.stops.models  # noqa: F401  (registers workflow_stop)
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    TenantStatus,
    User,
    UserStatus,
)
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead
from backend.shared.database.base import Base
from backend.shared.database.urls import database_url_from_environment

SCHEMA_NAME = "workflow_stop_test"


@dataclass(frozen=True, slots=True)
class LeadFixture:
    """One tenant, owner membership, contact and lead."""

    tenant_id: UUID
    user_id: UUID
    membership_id: UUID
    contact_id: UUID
    lead_id: UUID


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
        pytest.skip("PostgreSQL is not reachable; start the local Compose stack")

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


async def _create_identity(session: AsyncSession, label: str) -> tuple[Tenant, User, Membership]:
    user = User(email=f"stop-{label}-{uuid4().hex}@example.test", status=UserStatus.ACTIVE)
    session.add(user)
    await session.flush()
    tenant = Tenant(
        name=f"Stop Tenant {label}",
        slug=f"stop-{label}-{uuid4().hex[:12]}",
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
    return tenant, user, membership


@pytest.fixture
async def leads(session: AsyncSession) -> tuple[LeadFixture, LeadFixture]:
    """Create two isolated tenants, each with one contact and one lead."""
    fixtures: list[LeadFixture] = []
    for label in ("a", "b"):
        tenant, user, membership = await _create_identity(session, label)
        contact = Contact(tenant_id=tenant.id, display_name=f"Contact {label}")
        session.add(contact)
        await session.flush()
        lead = Lead(
            tenant_id=tenant.id,
            contact_id=contact.id,
            source="manual",
        )
        session.add(lead)
        await session.flush()
        fixtures.append(
            LeadFixture(
                tenant_id=tenant.id,
                user_id=user.id,
                membership_id=membership.id,
                contact_id=contact.id,
                lead_id=lead.id,
            )
        )
    await session.commit()
    return fixtures[0], fixtures[1]
