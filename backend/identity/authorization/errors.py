"""授权的预期失败类型（CF-013）。

这些异常属于领域层，由 API 依赖映射为 ``403`` / ``404`` 问题响应。
"""

from backend.identity.authorization.permissions import Permission


class AuthorizationError(Exception):
    """授权失败的基类。"""


class PermissionDeniedError(AuthorizationError):
    """当前角色缺少执行操作所需的权限。"""

    def __init__(self, permission: Permission) -> None:
        self.permission = permission
        super().__init__(f"permission denied: {permission.value}")


class ObjectNotFoundError(AuthorizationError):
    """对象不属于当前租户。

    对调用方呈现为 ``404`` 而不是 ``403``，避免泄露其他租户对象的存在性。
    """

    def __init__(self) -> None:
        super().__init__("resource not found")
