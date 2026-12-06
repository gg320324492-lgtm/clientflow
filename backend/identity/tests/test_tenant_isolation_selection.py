"""Membership selection boundaries for cross-tenant isolation (CF-014).

These service-level checks complement the HTTP matrix: the caller can only
choose among memberships that belong to them and are currently selectable.
A forged membership id, a foreign membership, or an inactive membership must
never widen the derived tenant context, and an invalid explicit selection must
not silently fall back to another active membership.

Synthetic data only; requires PostgreSQL and skips otherwise.
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from tests.fixtures.tenants import TenantDataFactory

from backend.identity.models import MembershipRole, MembershipStatus, TenantStatus
from backend.identity.tenant.context import (
    TenantAccessDeniedError,
    TenantSelectionRequiredError,
)
from backend.identity.tenant.service import TenantContextService
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.database.urls import database_url_from_environment

pytestmark = [pytest.mark.integration, pytest.mark.tenant, pytest.mark.authorization]

SCHEMA_NAME = "tenant_isolation_test"


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a factory bound to a throw-away schema, or skip without PostgreSQL."""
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
        yield create_session_factory(engine)
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()


@pytest.fixture
def factory(session_factory: async_sessionmaker[AsyncSession]) -> TenantDataFactory:
    return TenantDataFactory(session_factory)


async def test_list_memberships_never_exposes_other_users(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    owner = await factory.create_user()
    outsider = await factory.create_user()
    shared_tenant = await factory.create_tenant(name="Shared Tenant")
    private_tenant = await factory.create_tenant(name="Private Tenant")
    await factory.create_membership(tenant=shared_tenant, user=owner)
    await factory.create_membership(tenant=private_tenant, user=outsider)

    async with session_factory() as db:
        summaries = await TenantContextService(db).list_memberships(owner.id)

    assert [summary.tenant_id for summary in summaries] == [shared_tenant.id]


async def test_selection_of_another_users_membership_is_denied(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    owner = await factory.create_user()
    outsider = await factory.create_user()
    owner_tenant = await factory.create_tenant(name="Owner Tenant")
    foreign_tenant = await factory.create_tenant(name="Foreign Tenant")
    await factory.create_membership(tenant=owner_tenant, user=owner)
    foreign_membership = await factory.create_membership(tenant=foreign_tenant, user=outsider)

    async with session_factory() as db:
        service = TenantContextService(db)
        with pytest.raises(TenantAccessDeniedError):
            await service.select(owner.id, foreign_membership.id)
        with pytest.raises(TenantAccessDeniedError):
            await service.resolve(owner.id, foreign_membership.id)

        context = await service.resolve(owner.id, None)

    assert context.tenant_id == owner_tenant.id


async def test_explicit_selection_is_authoritative_across_two_tenants(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    user = await factory.create_user()
    tenant_a = await factory.create_tenant(name="Tenant A")
    tenant_b = await factory.create_tenant(name="Tenant B")
    membership_a = await factory.create_membership(
        tenant=tenant_a,
        user=user,
        role=MembershipRole.OWNER,
    )
    membership_b = await factory.create_membership(
        tenant=tenant_b,
        user=user,
        role=MembershipRole.ADMIN,
    )

    async with session_factory() as db:
        service = TenantContextService(db)

        with pytest.raises(TenantSelectionRequiredError):
            await service.resolve(user.id, None)

        context_a = await service.resolve(user.id, membership_a.id)
        context_b = await service.resolve(user.id, membership_b.id)

    assert (context_a.tenant_id, context_a.role) == (tenant_a.id, MembershipRole.OWNER)
    assert (context_b.tenant_id, context_b.role) == (tenant_b.id, MembershipRole.ADMIN)


async def test_foreign_membership_cannot_be_selected_through_the_service(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    user = await factory.create_user()
    other_user = await factory.create_user()
    tenant = await factory.create_tenant(name="Tenant")
    foreign_tenant = await factory.create_tenant(name="Foreign Tenant")
    await factory.create_membership(tenant=tenant, user=user)
    foreign = await factory.create_membership(tenant=foreign_tenant, user=other_user)

    async with session_factory() as db:
        service = TenantContextService(db)
        with pytest.raises(TenantAccessDeniedError):
            await service.select(user.id, foreign.id)

        # The user's own membership still resolves; the foreign one never did.
        context = await service.resolve(user.id, None)

    assert context.tenant_id == tenant.id
    assert context.membership_id != foreign.id


async def test_inactive_selection_never_falls_back_to_an_active_membership(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    user = await factory.create_user()
    active_tenant = await factory.create_tenant(name="Active Tenant")
    paused_tenant = await factory.create_tenant(name="Paused Tenant")
    await factory.create_membership(tenant=active_tenant, user=user)
    paused_membership = await factory.create_membership(
        tenant=paused_tenant,
        user=user,
        status=MembershipStatus.SUSPENDED,
    )

    async with session_factory() as db:
        with pytest.raises(TenantAccessDeniedError):
            await TenantContextService(db).resolve(user.id, paused_membership.id)


async def test_suspended_tenant_membership_is_not_selectable(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    user = await factory.create_user()
    active_tenant = await factory.create_tenant(name="Active Tenant")
    suspended_tenant = await factory.create_tenant(
        name="Suspended Tenant",
        status=TenantStatus.SUSPENDED,
    )
    await factory.create_membership(tenant=active_tenant, user=user)
    suspended_membership = await factory.create_membership(
        tenant=suspended_tenant,
        user=user,
    )

    async with session_factory() as db:
        service = TenantContextService(db)
        summaries = {
            summary.tenant_id: summary for summary in await service.list_memberships(user.id)
        }
        with pytest.raises(TenantAccessDeniedError):
            await service.select(user.id, suspended_membership.id)
        with pytest.raises(TenantAccessDeniedError):
            await service.resolve(user.id, suspended_membership.id)

    assert summaries[active_tenant.id].selectable is True
    assert summaries[suspended_tenant.id].selectable is False


async def test_membership_suspended_after_selection_is_denied(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    user = await factory.create_user()
    tenant = await factory.create_tenant(name="Tenant")
    membership = await factory.create_membership(tenant=tenant, user=user)

    async with session_factory() as db:
        service = TenantContextService(db)
        assert (await service.resolve(user.id, membership.id)).tenant_id == tenant.id

    await factory.set_membership_status(membership.id, MembershipStatus.SUSPENDED)

    async with session_factory() as db:
        with pytest.raises(TenantAccessDeniedError):
            await TenantContextService(db).resolve(user.id, membership.id)


async def test_user_without_membership_cannot_derive_a_context(
    session_factory: async_sessionmaker[AsyncSession],
    factory: TenantDataFactory,
) -> None:
    user = await factory.create_user()

    async with session_factory() as db:
        service = TenantContextService(db)
        with pytest.raises(TenantAccessDeniedError):
            await service.resolve(user.id, None)
