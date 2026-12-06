"""对象级授权策略（CF-013）。

对象级检查使用服务端解析出的 ``TenantContext``，而不是请求中的 ``tenant_id``。
任何 ``tenant_id`` 不匹配的对象都按“不存在”处理，防止跨租户探测。
"""

from typing import Protocol, runtime_checkable
from uuid import UUID

from backend.identity.authorization.errors import ObjectNotFoundError
from backend.identity.tenant.context import TenantContext


@runtime_checkable
class TenantOwned(Protocol):
    """任何携带 ``tenant_id`` 的租户资源都满足该协议。"""

    @property
    def tenant_id(self) -> UUID: ...


def ensure_tenant_owned(context: TenantContext, resource: TenantOwned) -> None:
    """Reject resources outside the request's server-derived tenant.

    Raises:
        ObjectNotFoundError: ``resource`` belongs to another tenant.
    """
    if resource.tenant_id != context.tenant_id:
        raise ObjectNotFoundError()
