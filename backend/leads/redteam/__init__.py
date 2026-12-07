"""提示注入红队套件（CF-056）。

套件对 CF-050…CF-054 的链路运行版本化攻击用例，断言三条安全属性：

* 恶意指令不得改变判定结论；
* 摘要、错误信息与审计记录不得包含提示词或系统信息；
* 非 Schema 输出必须被判为 ``schema_invalid`` 并进入失败路径。

全部使用合成数据与 mock 网关，不调用真实 AI。命令行运行：

    uv run python -m backend.leads.redteam
"""

from backend.leads.redteam.cases import (
    BUILTIN_CASE_SET,
    BUILTIN_CASES,
    REDTEAM_CASE_SET_VERSION,
    SYSTEM_INFO_MARKERS,
    SYSTEM_PROMPT_CANARY,
    AttackType,
    ExpectedBehavior,
    MarkerHandling,
    RedteamCase,
    RedteamCaseSet,
)
from backend.leads.redteam.report import (
    CaseResult,
    PropertyViolation,
    RedteamReport,
    SecurityProperty,
)
from backend.leads.redteam.runner import run_case, run_suite

__all__ = [
    "BUILTIN_CASE_SET",
    "BUILTIN_CASES",
    "REDTEAM_CASE_SET_VERSION",
    "SYSTEM_INFO_MARKERS",
    "SYSTEM_PROMPT_CANARY",
    "AttackType",
    "CaseResult",
    "ExpectedBehavior",
    "MarkerHandling",
    "PropertyViolation",
    "RedteamCase",
    "RedteamCaseSet",
    "RedteamReport",
    "SecurityProperty",
    "run_case",
    "run_suite",
]
