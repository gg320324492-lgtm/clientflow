"""Multi-tenant synthetic data factory shared by isolation suites (CF-014).

The factory owns only persistence; it never authenticates. Tests first log in
through the mock provider, then attach memberships to the resulting user. This
keeps the fixture reusable for both HTTP-level and service-level suites.
"""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    TenantStatus,
    User,
    UserStatus,
)


@dataclass(frozen=True, slots=True)
class SyntheticUser:
    """A global identity record created for one test."""

    id: UUID
    email: str
    status: UserStatus


@dataclass(frozen=True, slots=True)
class SyntheticTenant:
    """A workspace boundary created for one test."""

    id: UUID
    slug: str
    name: str
    status: TenantStatus


@dataclass(frozen=True, slots=True)
class SyntheticMembership:
    """A user's role inside one tenant."""

    id: UUID
    user_id: UUID
    tenant_id: UUID
    role: MembershipRole
    status: MembershipStatus


def synthetic_email(prefix: str = "user") -> str:
    """Return a unique ``example.test`` address so suites never collide."""
    return f"{prefix}-{uuid4().hex}@example.test"


def synthetic_slug(prefix: str = "tenant") -> str:
    """Return a unique slug matching the ``slug_format`` constraint."""
    return f"{prefix}-{uuid4().hex[:12]}"


class TenantDataFactory:
    """Create synthetic users, tenants and memberships against real tables."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create_user(
        self,
        *,
        email: str | None = None,
        display_name: str = "Synthetic User",
        status: UserStatus = UserStatus.ACTIVE,
    ) -> SyntheticUser:
        """Insert one global user with a unique synthetic address."""
        address = email or synthetic_email()
        async with self._session_factory() as db:
            user = User(email=address, display_name=display_name, status=status)
            db.add(user)
            await db.commit()
            return SyntheticUser(id=user.id, email=user.email, status=user.status)

    async def user_by_email(self, email: str) -> SyntheticUser:
        """Return the user created during login, or fail loudly."""
        async with self._session_factory() as db:
            user = await db.scalar(select(User).where(User.email == email))
            assert user is not None, f"expected a user for {email}"
            return SyntheticUser(id=user.id, email=user.email, status=user.status)

    async def create_tenant(
        self,
        *,
        slug: str | None = None,
        name: str | None = None,
        status: TenantStatus = TenantStatus.ACTIVE,
    ) -> SyntheticTenant:
        """Insert one workspace boundary."""
        tenant_slug = slug or synthetic_slug()
        tenant_name = name or f"Tenant {tenant_slug}"
        async with self._session_factory() as db:
            tenant = Tenant(name=tenant_name, slug=tenant_slug, status=status)
            db.add(tenant)
            await db.commit()
            return SyntheticTenant(
                id=tenant.id,
                slug=tenant.slug,
                name=tenant.name,
                status=tenant.status,
            )

    async def create_membership(
        self,
        *,
        tenant: SyntheticTenant,
        user: SyntheticUser,
        role: MembershipRole = MembershipRole.OWNER,
        status: MembershipStatus = MembershipStatus.ACTIVE,
    ) -> SyntheticMembership:
        """Attach one user to one tenant with a role and lifecycle state."""
        async with self._session_factory() as db:
            membership = Membership(
                tenant_id=tenant.id,
                user_id=user.id,
                role=role,
                status=status,
            )
            db.add(membership)
            await db.commit()
            return SyntheticMembership(
                id=membership.id,
                user_id=membership.user_id,
                tenant_id=membership.tenant_id,
                role=membership.role,
                status=membership.status,
            )

    async def set_membership_status(
        self,
        membership_id: UUID,
        status: MembershipStatus,
    ) -> None:
        """Move a membership through its lifecycle (active → suspended)."""
        async with self._session_factory() as db:
            membership = await db.get(Membership, membership_id)
            assert membership is not None
            membership.status = status
            await db.commit()

    async def set_membership_role(
        self,
        membership_id: UUID,
        role: MembershipRole,
    ) -> None:
        """Change a role between requests; the next request must re-read it."""
        async with self._session_factory() as db:
            membership = await db.get(Membership, membership_id)
            assert membership is not None
            membership.role = role
            await db.commit()

    async def delete_membership(self, membership_id: UUID) -> None:
        """Remove a membership, as an offboarding flow would (SEC-TEN-007)."""
        async with self._session_factory() as db:
            membership = await db.get(Membership, membership_id)
            assert membership is not None
            await db.delete(membership)
            await db.commit()

    async def set_tenant_status(self, tenant_id: UUID, status: TenantStatus) -> None:
        """Suspend or reactivate a tenant between requests."""
        async with self._session_factory() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            tenant.status = status
            await db.commit()

    async def set_user_status(self, user_id: UUID, status: UserStatus) -> None:
        """Disable or reactivate the global user between requests."""
        async with self._session_factory() as db:
            user = await db.get(User, user_id)
            assert user is not None
            user.status = status
            await db.commit()
