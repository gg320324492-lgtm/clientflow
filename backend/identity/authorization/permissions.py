"""角色到权限的静态矩阵（CF-013）。

权限判断只依据服务端解析出的 ``MembershipRole``；请求体、查询参数或请求头
永远不能指定角色或扩大权限。矩阵按累计层级定义：

    Viewer ⊂ Operator ⊂ Admin ⊂ Owner

每一层都包含下一层的全部权限，便于审计与复用。
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from backend.identity.models import MembershipRole


class Permission(StrEnum):
    """可授权的操作，值为 ``resource:action``，用于日志与审计。"""

    # 只读能力：所有角色可用
    WORKSPACE_READ = "workspace:read"
    DASHBOARD_READ = "dashboard:read"
    LEAD_READ = "lead:read"
    ACTIVITY_READ = "activity:read"
    REVIEW_READ = "review:read"
    SETTINGS_READ = "settings:read"
    TEAM_READ = "team:read"
    INTEGRATION_READ = "integration:read"
    WORKFLOW_READ = "workflow:read"
    COMMUNICATION_READ = "communication:read"
    # Data subject requests are a privileged governance surface, not a normal
    # operator action: they expose and destroy a person's whole record.
    DSR_MANAGE = "dsr:manage"

    # Operator：处理线索、评审与可重试操作
    LEAD_WRITE = "lead:write"
    LEAD_ASSIGN = "lead:assign"
    REVIEW_RESOLVE = "review:resolve"
    FOLLOWUP_PAUSE = "followup:pause"
    OPERATION_RETRY = "operation:retry"
    # 只读助手查询。操作本身不写数据；它是 Operator 能力是因为每次查询都会
    # 产生一次 AI provider 调用（成本），且会汇总资格/运行等运营记录。
    ASSISTANT_QUERY = "assistant:query"

    # Admin：管理设置、团队、集成与工作流，可删除线索、手动对账
    LEAD_DELETE = "lead:delete"
    SETTINGS_MANAGE = "settings:manage"
    TEAM_MANAGE = "team:manage"
    INTEGRATION_MANAGE = "integration:manage"
    CREDENTIAL_MANAGE = "credential:manage"
    WORKFLOW_MANAGE = "workflow:manage"
    OPERATION_RECONCILE = "operation:reconcile"
    COMMUNICATION_MANAGE = "communication:manage"

    # Owner：工作区级、发布与治理能力
    WORKFLOW_PUBLISH = "workflow:publish"
    POLICY_MANAGE = "policy:manage"
    COMMUNICATION_POLICY_MANAGE = "communication:policy_manage"
    WORKSPACE_MANAGE = "workspace:manage"
    WORKSPACE_TRANSFER_OWNERSHIP = "workspace:transfer_ownership"
    WORKSPACE_DELETE = "workspace:delete"


READ_ONLY_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.WORKSPACE_READ,
        Permission.DASHBOARD_READ,
        Permission.LEAD_READ,
        Permission.ACTIVITY_READ,
        Permission.REVIEW_READ,
        Permission.SETTINGS_READ,
        Permission.TEAM_READ,
        Permission.INTEGRATION_READ,
        Permission.WORKFLOW_READ,
        Permission.COMMUNICATION_READ,
    }
)

OPERATOR_PERMISSIONS: frozenset[Permission] = READ_ONLY_PERMISSIONS | frozenset(
    {
        Permission.LEAD_WRITE,
        Permission.LEAD_ASSIGN,
        Permission.REVIEW_RESOLVE,
        Permission.FOLLOWUP_PAUSE,
        Permission.OPERATION_RETRY,
        Permission.ASSISTANT_QUERY,
    }
)

ADMIN_PERMISSIONS: frozenset[Permission] = OPERATOR_PERMISSIONS | frozenset(
    {
        Permission.LEAD_DELETE,
        Permission.SETTINGS_MANAGE,
        Permission.TEAM_MANAGE,
        Permission.INTEGRATION_MANAGE,
        Permission.CREDENTIAL_MANAGE,
        Permission.WORKFLOW_MANAGE,
        Permission.OPERATION_RECONCILE,
        Permission.COMMUNICATION_MANAGE,
        Permission.DSR_MANAGE,
    }
)

OWNER_PERMISSIONS: frozenset[Permission] = ADMIN_PERMISSIONS | frozenset(
    {
        Permission.WORKFLOW_PUBLISH,
        Permission.POLICY_MANAGE,
        Permission.COMMUNICATION_POLICY_MANAGE,
        Permission.WORKSPACE_MANAGE,
        Permission.WORKSPACE_TRANSFER_OWNERSHIP,
        Permission.WORKSPACE_DELETE,
    }
)

ROLE_PERMISSIONS: Mapping[MembershipRole, frozenset[Permission]] = MappingProxyType(
    {
        MembershipRole.OWNER: OWNER_PERMISSIONS,
        MembershipRole.ADMIN: ADMIN_PERMISSIONS,
        MembershipRole.OPERATOR: OPERATOR_PERMISSIONS,
        MembershipRole.VIEWER: READ_ONLY_PERMISSIONS,
    }
)


def permissions_for_role(role: MembershipRole) -> frozenset[Permission]:
    """Return the immutable permission set granted to ``role``."""
    return ROLE_PERMISSIONS[role]
