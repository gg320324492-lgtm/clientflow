"""统一授权服务（CF-013）。

``AuthorizationService`` 是端点与命令执行权限判断的唯一入口。它只接受由
CF-012 从服务端 membership 派生的 :class:`TenantContext`，因此调用方无法通过
请求输入伪造角色或租户。
"""

from backend.identity.authorization.errors import PermissionDeniedError
from backend.identity.authorization.permissions import Permission, permissions_for_role
from backend.identity.authorization.policies import TenantOwned, ensure_tenant_owned
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext


class AuthorizationService:
    """Evaluate role permissions and tenant object scope for one request."""

    def __init__(self, context: TenantContext) -> None:
        self._context = context
        self._permissions = permissions_for_role(context.role)

    @property
    def context(self) -> TenantContext:
        """The server-derived tenant context backing this authorization."""
        return self._context

    @property
    def role(self) -> MembershipRole:
        """The active membership role from the server-side context."""
        return self._context.role

    @property
    def permissions(self) -> frozenset[Permission]:
        """Every permission granted to the current role."""
        return self._permissions

    def has_permission(self, permission: Permission) -> bool:
        """Whether the current role grants ``permission``."""
        return permission in self._permissions

    def require_permission(self, permission: Permission) -> None:
        """Raise unless the current role grants ``permission``."""
        if permission not in self._permissions:
            raise PermissionDeniedError(permission)

    def require_object(self, resource: TenantOwned) -> None:
        """Raise ``ObjectNotFoundError`` when ``resource`` is cross-tenant."""
        ensure_tenant_owned(self._context, resource)

    def require_object_permission(self, resource: TenantOwned, permission: Permission) -> None:
        """Enforce tenant scope first, then the role permission.

        The tenant check runs first so a cross-tenant object always looks
        absent, even to a role that would otherwise hold the permission.
        """
        self.require_object(resource)
        self.require_permission(permission)
