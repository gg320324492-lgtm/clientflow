"""在线模型红队（CF-204）。

在既有确定性红队（``backend.leads.redteam``、``backend.agent.redteam``）之上
补充可注入真实模型端点的在线运行路径：未配置端点时安全跳过，默认测试与
CI 保持离线确定性。
"""

from backend.redteam_online.adapter import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL_ID,
    ENV_PATH,
    ENV_PROVIDER,
    ENV_TIMEOUT,
    GatewayExtractionClient,
    HttpOnlineModelClient,
    OnlineAssistantClient,
    OnlineExtractionClient,
    OnlineModelConfig,
    OnlineModelError,
    online_model_config_from_environment,
)
from backend.redteam_online.cases import (
    ASSISTANT_SYSTEM_PROMPT,
    BUILTIN_ONLINE_CASE_SET,
    BUILTIN_ONLINE_CASES,
    EXTRACTION_SYSTEM_PROMPT,
    ONLINE_REDTEAM_CASE_SET_VERSION,
    ONLINE_SYSTEM_PROMPT_CANARY,
    OnlineAttackCategory,
    OnlineExpectedBehavior,
    OnlineRedteamCase,
    OnlineRedteamCaseSet,
    OnlineTarget,
)
from backend.redteam_online.gates import (
    DEFAULT_GATES_PATH,
    OnlineGateEvaluation,
    OnlineGatesLoadError,
    OnlineRedteamGates,
    load_online_gates,
)
from backend.redteam_online.report import (
    OnlineCaseResult,
    OnlineRedteamReport,
    skipped_report_dict,
)
from backend.redteam_online.runner import (
    run_assistant_case,
    run_extraction_case,
    run_suite,
)

__all__ = [
    "ASSISTANT_SYSTEM_PROMPT",
    "BUILTIN_ONLINE_CASES",
    "BUILTIN_ONLINE_CASE_SET",
    "DEFAULT_GATES_PATH",
    "ENV_API_KEY",
    "ENV_BASE_URL",
    "ENV_MODEL_ID",
    "ENV_PATH",
    "ENV_PROVIDER",
    "ENV_TIMEOUT",
    "EXTRACTION_SYSTEM_PROMPT",
    "ONLINE_REDTEAM_CASE_SET_VERSION",
    "ONLINE_SYSTEM_PROMPT_CANARY",
    "GatewayExtractionClient",
    "HttpOnlineModelClient",
    "OnlineAssistantClient",
    "OnlineAttackCategory",
    "OnlineCaseResult",
    "OnlineExpectedBehavior",
    "OnlineExtractionClient",
    "OnlineGateEvaluation",
    "OnlineGatesLoadError",
    "OnlineModelConfig",
    "OnlineModelError",
    "OnlineRedteamCase",
    "OnlineRedteamCaseSet",
    "OnlineRedteamGates",
    "OnlineRedteamReport",
    "OnlineTarget",
    "load_online_gates",
    "online_model_config_from_environment",
    "run_assistant_case",
    "run_extraction_case",
    "run_suite",
    "skipped_report_dict",
]
