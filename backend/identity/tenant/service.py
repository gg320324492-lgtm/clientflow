"""Resolve and select tenant context from server-side membership records.

The service never accepts a caller-supplied tenant id. The only caller input
it considers is a membership id, and that id is validated against memberships
owned by the authenticated user.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import Membership, Tenant
from backend.identity.tenant.context import (
    MembershipSummary,
    TenantAccessDeniedError,
    TenantContext,
    TenantSelectionRequiredError,
)


def _summary(membership: Membership, tenant: Tenant) -> MembershipSummary:
    return MembershipSummary(
        membership_id=membership.id,
        tenant_id=tenant.id,
        tenant_slug=tenant.slug,
        tenant_name=tenant.name,
        role=membership.role,
        membership_status=membership.status,
        tenant_status=tenant.status,
    )


def _context(user_id: UUID, summary: MembershipSummary) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=summary.tenant_id,
        tenant_slug=summary.tenant_slug,
        tenant_name=summary.tenant_name,
        membership_id=summary.membership_id,
        role=summary.role,
    )


class TenantContextService:
    """List memberships and resolve the active tenant for one user."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_memberships(self, user_id: UUID) -> list[MembershipSummary]:
        """Return every membership owned by the user with its tenant status."""
        statement = (
            select(Membership, Tenant)
            .join(Tenant, Tenant.id == Membership.tenant_id)
            .where(Membership.user_id == user_id)
            .order_by(Tenant.name, Membership.id)
        )
        rows = (await self._db.execute(statement)).all()
        return [_summary(membership, tenant) for membership, tenant in rows]

    async def resolve(
        self,
        user_id: UUID,
        selected_membership_id: UUID | None,
    ) -> TenantContext:
        """Derive the request tenant from the session's explicit selection.

        Rules, in order:
        1. An explicit selection must exist, belong to the user and be active.
        2. Otherwise exactly one active membership is the default.
        3. No active membership is denied; several active memberships require
           an explicit selection instead of an arbitrary fallback.
        """
        memberships = await self.list_memberships(user_id)
        if selected_membership_id is not None:
            selected = next(
                (
                    membership
                    for membership in memberships
                    if membership.membership_id == selected_membership_id
                ),
                None,
            )
            if selected is None or not selected.selectable:
                raise TenantAccessDeniedError("selected membership is not active")
            return _context(user_id, selected)

        active = [membership for membership in memberships if membership.selectable]
        if not active:
            raise TenantAccessDeniedError("user has no active tenant membership")
        if len(active) > 1:
            raise TenantSelectionRequiredError("explicit tenant selection is required")
        return _context(user_id, active[0])

    async def select(self, user_id: UUID, membership_id: UUID) -> TenantContext:
        """Validate an explicit membership choice for the authenticated user."""
        memberships = await self.list_memberships(user_id)
        selected = next(
            (membership for membership in memberships if membership.membership_id == membership_id),
            None,
        )
        if selected is None or not selected.selectable:
            raise TenantAccessDeniedError("membership is not available for selection")
        return _context(user_id, selected)
