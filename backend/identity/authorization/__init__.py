"""Server-enforced role and object authorization (CF-013)."""

from backend.identity.authorization.errors import (
    AuthorizationError,
    ObjectNotFoundError,
    PermissionDeniedError,
)
from backend.identity.authorization.permissions import (
    ADMIN_PERMISSIONS,
    OPERATOR_PERMISSIONS,
    OWNER_PERMISSIONS,
    READ_ONLY_PERMISSIONS,
    ROLE_PERMISSIONS,
    Permission,
    permissions_for_role,
)
from backend.identity.authorization.policies import TenantOwned, ensure_tenant_owned
from backend.identity.authorization.service import AuthorizationService

__all__ = [
    "ADMIN_PERMISSIONS",
    "OPERATOR_PERMISSIONS",
    "OWNER_PERMISSIONS",
    "READ_ONLY_PERMISSIONS",
    "ROLE_PERMISSIONS",
    "AuthorizationError",
    "AuthorizationService",
    "ObjectNotFoundError",
    "Permission",
    "PermissionDeniedError",
    "TenantOwned",
    "ensure_tenant_owned",
    "permissions_for_role",
]
