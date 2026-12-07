"""Read-only assistant query service (CF-080).

Flow of one query:

1. fail closed if no provider is configured;
2. let the provider propose tool calls from the fixed allowlist;
3. validate the whole plan, then execute it with the server-derived tenant
   scope;
4. compose a summary grounded in the structured tool results;
5. record exactly one audit entry, on every path.

Security invariants enforced here, not by the provider:

* ``tenant_id`` is an argument of :meth:`query` and is threaded into every tool
  execution. The provider never receives it and cannot set it;
* a plan naming a tool outside the allowlist, or passing an argument the tool
  does not declare, is rejected before any tool runs;
* a provider may cite only source ids that a tool actually returned;
* when every tool finds nothing, the answer is an explicit unknown rather than
  a fabricated statement.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from backend.agent.audit import (
    AgentAuditSink,
    AgentCallAuditEntry,
    AgentCallOutcome,
)
from backend.agent.conversation.models import (
    NO_RESULT_MESSAGE,
    AssistantAnswer,
)
from backend.agent.errors import (
    AgentDisabledError,
    AgentError,
    AgentErrorCategory,
    AgentPlanRejectedError,
    AgentProviderError,
    AgentTimeoutError,
)
from backend.agent.ports import (
    DEFAULT_AGENT_TIMEOUT_SECONDS,
    MAX_QUESTION_LENGTH,
    AssistantDraft,
    AssistantProviderPort,
    PlannedToolCall,
)
from backend.agent.tools.base import (
    AssistantToolContext,
    SourceReference,
    ToolObservation,
    UnknownNotice,
)
from backend.agent.tools.registry import (
    ValidatedToolCall,
    execute_tool,
    tool_descriptors,
    validate_plan,
)

MAX_SUMMARY_LENGTH = 4_000

_TOOL_SET_UNKNOWN = UnknownNotice(
    code="no_tool_selected",
    message="助手没有选择任何检索步骤。",
)


@dataclass(slots=True)
class _CallState:
    """Values the audit entry needs, filled in as the query progresses."""

    tool_names: list[str] = field(default_factory=list)
    source_count: int = 0
    unknown_count: int = 0
    provider: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None


class AssistantService:
    """Tenant-scoped, fail-closed read-only assistant."""

    def __init__(
        self,
        *,
        provider: AssistantProviderPort,
        tools: AssistantToolContext,
        audit: AgentAuditSink,
        timeout_seconds: float = DEFAULT_AGENT_TIMEOUT_SECONDS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not timeout_seconds > 0:
            raise ValueError("timeout_seconds must be positive")
        self._provider = provider
        self._tools = tools
        self._audit = audit
        self._timeout_seconds = timeout_seconds
        self._clock = clock or (lambda: datetime.now(UTC))

    async def query(
        self,
        *,
        tenant_id: UUID,
        question: str,
        request_id: UUID | None = None,
    ) -> AssistantAnswer:
        """Answer one question within ``tenant_id``; exactly one audit entry."""
        request_id = request_id or uuid4()
        started_at = self._clock()
        started = time.perf_counter()
        state = _CallState()
        outcome = AgentCallOutcome.INTERNAL_ERROR
        error_category: AgentErrorCategory | None = None

        try:
            if not self._provider.enabled:
                outcome = AgentCallOutcome.DISABLED
                raise AgentDisabledError("The assistant is not enabled.")
            state.provider = getattr(self._provider, "provider", None)

            normalized = _normalize_question(question)
            planned = await self._plan(normalized, request_id)
            validated = validate_plan(planned)
            state.tool_names = [call.tool for call in validated]
            observations = await self._execute(validated, tenant_id)

            sources = _dedupe_sources(observations)
            unknowns = _collect_unknowns(observations)
            ambiguity = _ambiguous_target_unknown(observations)
            if ambiguity is not None:
                unknowns = (*unknowns, ambiguity)
            state.source_count = len(sources)
            state.unknown_count = len(unknowns)

            if not validated:
                unknowns = (*unknowns, _TOOL_SET_UNKNOWN)

            if not any(observation.found for observation in observations):
                outcome = AgentCallOutcome.SUCCEEDED
                return AssistantAnswer(
                    request_id=request_id,
                    enabled=True,
                    answer=NO_RESULT_MESSAGE,
                    sources=sources,
                    unknowns=unknowns,
                    tool_names=tuple(state.tool_names),
                    tool_observations=observations,
                    provider=state.provider,
                    model_id=state.model_id,
                )

            draft = await self._compose(normalized, observations, request_id)
            state.provider = draft.provider or state.provider
            state.model_id = draft.model_id
            state.prompt_version = draft.prompt_version

            revalidated, rejected = _validate_references(draft, sources)
            if rejected:
                unknowns = (
                    *unknowns,
                    UnknownNotice(
                        code="unverified_reference",
                        message="模型引用了工具未返回的来源，已忽略。",
                    ),
                )
                state.unknown_count = len(unknowns)

            outcome = AgentCallOutcome.SUCCEEDED
            return AssistantAnswer(
                request_id=request_id,
                enabled=True,
                answer=_bounded_summary(draft.summary),
                sources=revalidated,
                unknowns=unknowns,
                tool_names=tuple(state.tool_names),
                tool_observations=observations,
                provider=state.provider,
                model_id=state.model_id,
            )
        except AgentDisabledError as error:
            outcome = AgentCallOutcome.DISABLED
            error_category = error.category
            state.provider = None
            raise
        except AgentPlanRejectedError as error:
            outcome = AgentCallOutcome.INVALID_PLAN
            error_category = error.category
            raise
        except AgentTimeoutError as error:
            outcome = AgentCallOutcome.TIMEOUT
            error_category = error.category
            raise
        except AgentProviderError as error:
            outcome = AgentCallOutcome.FAILED
            error_category = error.category
            raise
        except AgentError as error:  # pragma: no cover - defensive
            outcome = AgentCallOutcome.FAILED
            error_category = error.category
            raise
        except Exception:
            outcome = AgentCallOutcome.INTERNAL_ERROR
            raise
        finally:
            await self._audit.record(
                AgentCallAuditEntry(
                    request_id=request_id,
                    tenant_id=tenant_id,
                    outcome=outcome,
                    latency_ms=_elapsed_ms(started),
                    started_at=started_at,
                    timeout_seconds=self._timeout_seconds,
                    tool_names=tuple(state.tool_names),
                    source_count=state.source_count,
                    unknown_count=state.unknown_count,
                    provider=state.provider,
                    model_id=state.model_id,
                    prompt_version=state.prompt_version,
                    error_category=error_category,
                )
            )

    async def _plan(self, question: str, request_id: UUID) -> Sequence[PlannedToolCall]:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await self._provider.plan(
                    question,
                    tool_descriptors(),
                    request_id=request_id,
                )
        except TimeoutError:
            raise AgentTimeoutError("The assistant provider timed out.") from None
        except AgentError:
            raise
        except Exception:
            raise AgentProviderError("The assistant provider failed to plan.") from None

    async def _compose(
        self,
        question: str,
        observations: Sequence[ToolObservation],
        request_id: UUID,
    ) -> AssistantDraft:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await self._provider.compose(
                    question,
                    observations,
                    request_id=request_id,
                )
        except TimeoutError:
            raise AgentTimeoutError("The assistant provider timed out.") from None
        except AgentError:
            raise
        except Exception:
            raise AgentProviderError("The assistant provider failed to compose.") from None

    async def _execute(
        self,
        calls: Sequence[ValidatedToolCall],
        tenant_id: UUID,
    ) -> tuple[ToolObservation, ...]:
        observations: list[ToolObservation] = []
        for call in calls:
            observations.append(await execute_tool(self._tools, tenant_id, call))
        return tuple(observations)


def _normalize_question(question: str) -> str:
    stripped = question.strip()
    if not stripped:
        raise AgentPlanRejectedError("The assistant question is empty.")
    return stripped[:MAX_QUESTION_LENGTH]


def _dedupe_sources(
    observations: Sequence[ToolObservation],
) -> tuple[SourceReference, ...]:
    seen: set[tuple[str, UUID]] = set()
    deduped: list[SourceReference] = []
    for observation in observations:
        for source in observation.sources:
            key = (source.kind, source.id)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(source)
    return tuple(deduped)


def _collect_unknowns(
    observations: Sequence[ToolObservation],
) -> tuple[UnknownNotice, ...]:
    seen: set[tuple[str, str]] = set()
    collected: list[UnknownNotice] = []
    for observation in observations:
        for unknown in observation.unknowns:
            key = (unknown.code, unknown.message)
            if key in seen:
                continue
            seen.add(key)
            collected.append(unknown)
    return tuple(collected)


def _ambiguous_target_unknown(
    observations: Sequence[ToolObservation],
) -> UnknownNotice | None:
    """Surface an ambiguous search instead of silently answering with one row.

    A keyword search can legitimately match several leads. The tool returns
    every match and a source for each, but a composed answer that names one of
    them would be picking a target the operator did not identify. The service
    therefore adds a stable ``ambiguous_target`` unknown whenever a search
    matched more than one lead and no single-lead tool narrowed the result to
    one of those matches.
    """
    candidates: set[str] = set()
    narrowed: set[str] = set()
    for observation in observations:
        data = observation.data or {}
        if observation.tool == "search_leads" and observation.found:
            rows = data.get("leads")
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and isinstance(row.get("lead_id"), str):
                        candidates.add(row["lead_id"])
        if observation.tool in {"get_lead_detail", "get_lead_records"} and observation.found:
            lead = data.get("lead")
            if isinstance(lead, dict) and isinstance(lead.get("lead_id"), str):
                narrowed.add(lead["lead_id"])
    if len(candidates) >= 2 and not (candidates & narrowed):
        return UnknownNotice(
            code="ambiguous_target",
            message="检索到多条匹配线索，请指明具体是哪一条。",
        )
    return None


def _validate_references(
    draft: AssistantDraft, sources: Sequence[SourceReference]
) -> tuple[tuple[SourceReference, ...], bool]:
    """Return the tool-returned sources and whether the draft invented any id.

    The returned references are always the sources the tools produced, never a
    subset chosen by the provider. A provider can therefore not add, remove or
    re-scope the evidence that backs an answer.
    """
    allowed = {source.id for source in sources}
    rejected = any(reference not in allowed for reference in draft.referenced_source_ids)
    return tuple(sources), rejected


def _bounded_summary(summary: str) -> str:
    stripped = summary.strip()
    if not stripped:
        return NO_RESULT_MESSAGE
    return stripped[:MAX_SUMMARY_LENGTH]


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000)))
