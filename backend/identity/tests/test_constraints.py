"""Database-enforced identity constraints.

These tests need a reachable PostgreSQL instance and skip otherwise. Start it
with ``docker compose -f infra/compose/docker-compose.yml up -d postgres``.
All data is synthetic.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    User,
)

pytestmark = pytest.mark.integration

ACTIVE = MembershipStatus.ACTIVE


async def _seed_tenant(session: AsyncSession, slug: str = "acme") -> Tenant:
    tenant = Tenant(name="Acme Workspace", slug=slug)
    session.add(tenant)
    await session.flush()
    return tenant


async def _seed_user(session: AsyncSession, email: str = "owner@example.com") -> User:
    user = User(email=email, display_name="Synthetic Owner")
    session.add(user)
    await session.flush()
    return user


def _membership(tenant_id: UUID, user_id: UUID, role: MembershipRole) -> Membership:
    return Membership(tenant_id=tenant_id, user_id=user_id, role=role, status=ACTIVE)


async def _count_memberships(session: AsyncSession) -> int:
    count = await session.scalar(select(func.count()).select_from(Membership))
    return int(count or 0)


async def test_duplicate_membership_is_rejected(session: AsyncSession) -> None:
    tenant = await _seed_tenant(session)
    user = await _seed_user(session)
    session.add(_membership(tenant.id, user.id, MembershipRole.OWNER))
    await session.flush()

    session.add(_membership(tenant.id, user.id, MembershipRole.VIEWER))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_same_user_may_join_multiple_tenants(session: AsyncSession) -> None:
    first = await _seed_tenant(session, slug="first")
    second = await _seed_tenant(session, slug="second")
    user = await _seed_user(session)

    session.add(_membership(first.id, user.id, MembershipRole.OWNER))
    session.add(_membership(second.id, user.id, MembershipRole.VIEWER))
    await session.flush()

    assert await _count_memberships(session) == 2


async def test_invalid_membership_role_is_rejected(session: AsyncSession) -> None:
    tenant = await _seed_tenant(session)
    user = await _seed_user(session)

    with pytest.raises(IntegrityError):
        await session.execute(
            text(
                "INSERT INTO membership (tenant_id, user_id, role, status) "
                "VALUES (CAST(:tenant_id AS uuid), CAST(:user_id AS uuid), "
                "'superuser', 'active')"
            ),
            {"tenant_id": str(tenant.id), "user_id": str(user.id)},
        )


async def test_invalid_membership_status_is_rejected(session: AsyncSession) -> None:
    tenant = await _seed_tenant(session)
    user = await _seed_user(session)

    with pytest.raises(IntegrityError):
        await session.execute(
            text(
                "INSERT INTO membership (tenant_id, user_id, role, status) "
                "VALUES (CAST(:tenant_id AS uuid), CAST(:user_id AS uuid), "
                "'owner', 'unknown')"
            ),
            {"tenant_id": str(tenant.id), "user_id": str(user.id)},
        )


async def test_invalid_tenant_status_is_rejected(session: AsyncSession) -> None:
    with pytest.raises(IntegrityError):
        await session.execute(
            text(
                "INSERT INTO tenant (name, slug, status) "
                "VALUES ('Bad Tenant', 'bad-tenant', 'unknown')"
            )
        )


async def test_membership_requires_an_existing_tenant(session: AsyncSession) -> None:
    user = await _seed_user(session)

    session.add(_membership(uuid4(), user.id, MembershipRole.OWNER))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_membership_requires_an_existing_user(session: AsyncSession) -> None:
    tenant = await _seed_tenant(session)

    session.add(_membership(tenant.id, uuid4(), MembershipRole.OWNER))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_duplicate_tenant_slug_is_rejected(session: AsyncSession) -> None:
    await _seed_tenant(session, slug="duplicate")

    session.add(Tenant(name="Another", slug="duplicate"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_duplicate_user_email_is_rejected(session: AsyncSession) -> None:
    await _seed_user(session, email="same@example.com")

    session.add(User(email="same@example.com", display_name="Another"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_deleting_a_tenant_removes_its_memberships(session: AsyncSession) -> None:
    tenant = await _seed_tenant(session)
    user = await _seed_user(session)
    session.add(_membership(tenant.id, user.id, MembershipRole.OWNER))
    await session.flush()

    await session.delete(tenant)
    await session.flush()

    assert await _count_memberships(session) == 0


async def test_deleting_a_user_removes_their_memberships(session: AsyncSession) -> None:
    tenant = await _seed_tenant(session)
    user = await _seed_user(session)
    session.add(_membership(tenant.id, user.id, MembershipRole.OWNER))
    await session.flush()

    await session.delete(user)
    await session.flush()

    assert await _count_memberships(session) == 0
