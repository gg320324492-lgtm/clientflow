"""Server-derived tenant context rules. Requires PostgreSQL; skips otherwise."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    TenantStatus,
    User,
)
from backend.identity.tenant.context import (
    TenantAccessDeniedError,
    TenantSelectionRequiredError,
)
from backend.identity.tenant.service import TenantContextService

pytestmark = pytest.mark.integration


def _user(email: str | None = None) -> User:
    return User(email=email or f"user-{uuid4().hex}@example.test", display_name="Synthetic")


async def _seed_membership(
    session: AsyncSession,
    user: User,
    *,
    slug: str,
    tenant_status: TenantStatus = TenantStatus.ACTIVE,
    membership_status: MembershipStatus = MembershipStatus.ACTIVE,
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[UUID, UUID]:
    tenant = Tenant(name=f"Tenant {slug}", slug=slug, status=tenant_status)
    session.add_all([user, tenant])
    await session.flush()
    membership = Membership(
        tenant_id=tenant.id,
        user_id=user.id,
        role=role,
        status=membership_status,
    )
    session.add(membership)
    await session.flush()
    return tenant.id, membership.id


async def test_single_active_membership_is_the_default(session: AsyncSession) -> None:
    user = _user()
    tenant_id, membership_id = await _seed_membership(session, user, slug="solo")

    context = await TenantContextService(session).resolve(user.id, None)

    assert context.user_id == user.id
    assert context.tenant_id == tenant_id
    assert context.membership_id == membership_id
    assert context.tenant_slug == "solo"
    assert context.role is MembershipRole.OWNER


async def test_user_without_membership_is_denied(session: AsyncSession) -> None:
    user = _user()
    session.add(user)
    await session.flush()

    with pytest.raises(TenantAccessDeniedError):
        await TenantContextService(session).resolve(user.id, None)


async def test_multiple_active_memberships_require_explicit_selection(
    session: AsyncSession,
) -> None:
    user = _user()
    await _seed_membership(session, user, slug="alpha")
    _, beta_membership = await _seed_membership(session, user, slug="beta")
    service = TenantContextService(session)

    with pytest.raises(TenantSelectionRequiredError):
        await service.resolve(user.id, None)

    context = await service.resolve(user.id, beta_membership)
    assert context.tenant_slug == "beta"


async def test_selection_must_belong_to_the_authenticated_user(
    session: AsyncSession,
) -> None:
    user = _user()
    await _seed_membership(session, user, slug="owned")
    _, foreign_membership = await _seed_membership(session, _user(), slug="foreign-tenant")
    service = TenantContextService(session)

    with pytest.raises(TenantAccessDeniedError):
        await service.resolve(user.id, foreign_membership)
    with pytest.raises(TenantAccessDeniedError):
        await service.select(user.id, foreign_membership)


async def test_suspended_membership_is_not_selectable(session: AsyncSession) -> None:
    user = _user()
    _, membership_id = await _seed_membership(
        session,
        user,
        slug="suspended-member",
        membership_status=MembershipStatus.SUSPENDED,
    )
    service = TenantContextService(session)

    with pytest.raises(TenantAccessDeniedError):
        await service.resolve(user.id, None)
    with pytest.raises(TenantAccessDeniedError):
        await service.select(user.id, membership_id)


async def test_suspended_tenant_is_not_selectable(session: AsyncSession) -> None:
    user = _user()
    _, membership_id = await _seed_membership(
        session,
        user,
        slug="suspended-tenant",
        tenant_status=TenantStatus.SUSPENDED,
    )
    service = TenantContextService(session)

    with pytest.raises(TenantAccessDeniedError):
        await service.resolve(user.id, membership_id)
    with pytest.raises(TenantAccessDeniedError):
        await service.select(user.id, membership_id)


async def test_invited_membership_does_not_grant_context(session: AsyncSession) -> None:
    user = _user()
    _, membership_id = await _seed_membership(
        session,
        user,
        slug="invited-only",
        membership_status=MembershipStatus.INVITED,
    )

    with pytest.raises(TenantAccessDeniedError):
        await TenantContextService(session).select(user.id, membership_id)


async def test_selected_membership_becoming_inactive_is_denied(
    session: AsyncSession,
) -> None:
    user = _user()
    _, membership_id = await _seed_membership(session, user, slug="revoked")
    member = await session.get(Membership, membership_id)
    assert member is not None
    member.status = MembershipStatus.SUSPENDED
    await session.flush()

    with pytest.raises(TenantAccessDeniedError):
        await TenantContextService(session).resolve(user.id, membership_id)


async def test_list_memberships_reports_statuses_and_selectable(
    session: AsyncSession,
) -> None:
    user = _user()
    await _seed_membership(session, user, slug="active-tenant")
    await _seed_membership(
        session,
        user,
        slug="paused-tenant",
        tenant_status=TenantStatus.SUSPENDED,
    )

    summaries = await TenantContextService(session).list_memberships(user.id)

    assert [summary.tenant_slug for summary in summaries] == [
        "active-tenant",
        "paused-tenant",
    ]
    assert [summary.selectable for summary in summaries] == [True, False]


async def test_selection_is_scoped_by_composite_membership_constraint(
    session: AsyncSession,
) -> None:
    """The database still enforces one membership per user and tenant."""
    user = _user()
    tenant_id, _ = await _seed_membership(session, user, slug="duplicate")

    session.add(
        Membership(
            tenant_id=tenant_id,
            user_id=user.id,
            role=MembershipRole.VIEWER,
            status=MembershipStatus.ACTIVE,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
