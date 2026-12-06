"""Tenant-context value objects and expected resolution failures (CF-012).

A :class:`TenantContext` is built only from an authenticated user's server-side
membership records. Request bodies, query strings and headers never supply
tenant identity.
"""

from dataclasses import dataclass
from uuid import UUID

from backend.identity.models import MembershipRole, MembershipStatus, TenantStatus


@dataclass(frozen=True, slots=True)
class MembershipSummary:
    """One user's membership in one tenant, including lifecycle statuses."""

    membership_id: UUID
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    role: MembershipRole
    membership_status: MembershipStatus
    tenant_status: TenantStatus

    @property
    def selectable(self) -> bool:
        """Whether this membership can currently scope requests."""
        return (
            self.membership_status is MembershipStatus.ACTIVE
            and self.tenant_status is TenantStatus.ACTIVE
        )


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Request-scoped tenant boundary derived from one active membership."""

    user_id: UUID
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    membership_id: UUID
    role: MembershipRole


class TenantContextError(Exception):
    """Base class for expected tenant-context failures."""


class TenantAccessDeniedError(TenantContextError):
    """The user has no active membership that can scope the request."""


class TenantSelectionRequiredError(TenantContextError):
    """Several active memberships exist and none has been explicitly chosen."""
