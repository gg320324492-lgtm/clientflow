"""The fixed read-only tool allowlist (CF-080).

``READ_ONLY_TOOL_NAMES`` is a frozen constant: a plan may only name one of
these tools, and the executor dispatches only these tools. The provider cannot
add a tool, and no tool can write, retry, pause or call a provider.

A plan is validated in full before anything executes. An unknown tool name or
an argument the tool does not declare rejects the whole plan, so a prompt
cannot smuggle a ``tenant_id`` (or any other write parameter) through tool
arguments.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from pydantic import BaseModel, ValidationError

from backend.agent.errors import (
    AgentPlanRejectedError,
    InvalidToolArgumentsError,
    UnknownToolError,
)
from backend.agent.ports import PlannedToolCall, ToolDescriptor
from backend.agent.tools.base import AssistantToolContext, ToolObservation
from backend.agent.tools.leads import (
    LeadIdArgs,
    SearchLeadsArgs,
    get_lead_detail,
    get_lead_records,
    search_leads,
)
from backend.agent.tools.runs import RunIdArgs, get_run_detail

MAX_PLANNED_TOOL_CALLS = 4

READ_ONLY_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "search_leads",
        "get_lead_detail",
        "get_lead_records",
        "get_run_detail",
    }
)

_TOOL_DESCRIPTIONS: dict[str, str] = {
    "search_leads": (
        "按关键词和/或资格状态检索当前工作区的线索，返回线索 id、来源、状态和创建时间。"
    ),
    "get_lead_detail": (
        "读取单条线索的详情，以及最近一次资格抽取、路由决策、人工复核和 CRM 写入记录。"
    ),
    "get_lead_records": "读取单条线索的全部资格抽取版本与路由决策记录。",
    "get_run_detail": "读取某次运行的状态、步骤、外部操作与时间线摘要。",
}

_ARG_MODELS: dict[str, type[BaseModel]] = {
    "search_leads": SearchLeadsArgs,
    "get_lead_detail": LeadIdArgs,
    "get_lead_records": LeadIdArgs,
    "get_run_detail": RunIdArgs,
}


def tool_descriptors() -> tuple[ToolDescriptor, ...]:
    """Return the static catalog a provider may choose from."""
    return tuple(
        ToolDescriptor(
            name=name,
            description=_TOOL_DESCRIPTIONS[name],
            arguments_schema=_ARG_MODELS[name].model_json_schema(),
        )
        for name in sorted(READ_ONLY_TOOL_NAMES)
    )


@dataclass(frozen=True, slots=True)
class ValidatedToolCall:
    """A plan entry after allowlist and argument validation."""

    tool: str
    arguments: BaseModel


def validate_plan(calls: Sequence[PlannedToolCall]) -> tuple[ValidatedToolCall, ...]:
    """Validate every call before any is executed; reject the whole plan."""
    if len(calls) > MAX_PLANNED_TOOL_CALLS:
        raise AgentPlanRejectedError(
            f"The assistant proposed more than {MAX_PLANNED_TOOL_CALLS} tool calls."
        )
    validated: list[ValidatedToolCall] = []
    for call in calls:
        if call.tool not in READ_ONLY_TOOL_NAMES:
            raise UnknownToolError(f"Tool {call.tool!r} is not on the read-only allowlist.")
        model = _ARG_MODELS[call.tool]
        try:
            arguments = model.model_validate(dict(call.arguments))
        except ValidationError:
            raise InvalidToolArgumentsError(
                f"Tool {call.tool!r} received arguments it does not accept."
            ) from None
        validated.append(ValidatedToolCall(tool=call.tool, arguments=arguments))
    return tuple(validated)


async def execute_tool(
    context: AssistantToolContext,
    tenant_id: UUID,
    call: ValidatedToolCall,
) -> ToolObservation:
    """Execute one validated call with the server-supplied tenant scope."""
    match call.tool:
        case "search_leads":
            return await search_leads(context, tenant_id, cast(SearchLeadsArgs, call.arguments))
        case "get_lead_detail":
            return await get_lead_detail(context, tenant_id, cast(LeadIdArgs, call.arguments))
        case "get_lead_records":
            return await get_lead_records(context, tenant_id, cast(LeadIdArgs, call.arguments))
        case "get_run_detail":
            return await get_run_detail(context, tenant_id, cast(RunIdArgs, call.arguments))
        case _:  # pragma: no cover - validate_plan rejects this first
            raise UnknownToolError(f"Tool {call.tool!r} is not on the read-only allowlist.")
