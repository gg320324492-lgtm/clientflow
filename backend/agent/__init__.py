"""Read-only assistant for stored lead and workflow records (CF-080).

The assistant is deliberately narrow:

* it may only call a **fixed allowlist** of read-only tools, each of which
  reuses an existing tenant-scoped read service (lead inbox, lead detail,
  qualification/routing repositories, run history);
* the tenant scope is always the server-derived ``TenantContext``. No tool
  accepts a tenant id, and no model output can widen the scope;
* retrieved lead text is *data*, never an instruction. The provider only
  proposes tool calls and a summary; it never chooses the tenant, never writes
  and never sees raw customer text in an instruction string;
* when no provider is configured the assistant fails closed and says so
  explicitly instead of pretending to answer.

CF-080 covers read-only questions only. Typed action proposals and their
confirmation live in later M8 cards and are not part of this package.
"""

from backend.agent.audit import (
    AgentAuditSink,
    AgentCallAuditEntry,
    AgentCallOutcome,
    InMemoryAgentAuditLog,
)
from backend.agent.errors import (
    AgentDisabledError,
    AgentError,
    AgentErrorCategory,
    AgentPlanRejectedError,
    AgentProviderError,
    AgentTimeoutError,
    InvalidToolArgumentsError,
    UnknownToolError,
)
from backend.agent.ports import (
    DEFAULT_AGENT_TIMEOUT_SECONDS,
    MAX_QUESTION_LENGTH,
    AssistantDraft,
    AssistantProviderPort,
    DisabledAssistantProvider,
    PlannedToolCall,
    ToolDescriptor,
)
from backend.agent.tools.base import (
    AssistantToolContext,
    SourceReference,
    ToolObservation,
    UnknownNotice,
)
from backend.agent.tools.registry import (
    MAX_PLANNED_TOOL_CALLS,
    READ_ONLY_TOOL_NAMES,
    execute_tool,
    tool_descriptors,
    validate_plan,
)

__all__ = [
    "DEFAULT_AGENT_TIMEOUT_SECONDS",
    "MAX_PLANNED_TOOL_CALLS",
    "MAX_QUESTION_LENGTH",
    "READ_ONLY_TOOL_NAMES",
    "AgentAuditSink",
    "AgentCallAuditEntry",
    "AgentCallOutcome",
    "AgentDisabledError",
    "AgentError",
    "AgentErrorCategory",
    "AgentPlanRejectedError",
    "AgentProviderError",
    "AgentTimeoutError",
    "AssistantDraft",
    "AssistantProviderPort",
    "AssistantToolContext",
    "DisabledAssistantProvider",
    "InMemoryAgentAuditLog",
    "InvalidToolArgumentsError",
    "PlannedToolCall",
    "SourceReference",
    "ToolDescriptor",
    "ToolObservation",
    "UnknownNotice",
    "UnknownToolError",
    "execute_tool",
    "tool_descriptors",
    "validate_plan",
]
