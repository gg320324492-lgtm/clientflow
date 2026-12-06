"""Identity domain: tenant, user and membership schema (CF-010).

Importing this package registers the models on ``Base.metadata`` so Alembic
can discover them. Authentication and authorization are later milestones.
"""

from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    TenantStatus,
    User,
    UserStatus,
)

__all__ = [
    "Membership",
    "MembershipRole",
    "MembershipStatus",
    "Tenant",
    "TenantStatus",
    "User",
    "UserStatus",
]
