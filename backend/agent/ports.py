"""Provider-neutral port for the read-only assistant (CF-080).

An adapter receives the operator's question plus the fixed tool catalog and
returns two bounded, structured values:

* a **plan** naming tool calls from the allowlist and their arguments;
* a **draft** answer that may cite source ids the tools actually returned.

The port deliberately has no tenant argument. Tenant scope is decided by the
service from the server-derived ``TenantContext`` before any tool runs, so a
provider (or a prompt injected into it) cannot widen it. Retrieved lead text is
passed to ``compose`` as a structured ``ToolObservation`` sequence, never
concatenated into an instruction string.

The default provider is :class:`DisabledAssistantProvider`: it performs no I/O
and refuses every call. A real adapter must be injected explicitly after the
model-provider decision (ADR-107), exactly like the SparkPost disabled
transport.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from backend.agent.errors import AgentDisabledError
from backend.agent.tools.base import ToolObservation

DEFAULT_AGENT_TIMEOUT_SECONDS = 20.0
MAX_QUESTION_LENGTH = 2_000


@dataclass(frozen=True, slots=True)
class ToolDescriptor:
    """A static, customer-data-free description of one allowlisted tool."""

    name: str
    description: str
    arguments_schema: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class PlannedToolCall:
    """One tool call proposed by the provider.

    ``arguments`` is untrusted. The service rejects any key the tool does not
    declare, so ``tenant_id`` can never travel through a plan.
    """

    tool: str
    arguments: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class AssistantDraft:
    """A provider's structured answer draft.

    ``referenced_source_ids`` is advisory: the service keeps only ids that a
    tool actually returned, so a provider cannot invent a reference.
    """

    summary: str
    referenced_source_ids: tuple[UUID, ...] = ()
    provider: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None


class AssistantProviderPort(Protocol):
    """Provider seam for planning tool calls and composing one answer."""

    @property
    def enabled(self) -> bool:
        """Whether a provider is configured and may be called."""
        ...

    async def plan(
        self,
        question: str,
        tools: Sequence[ToolDescriptor],
        *,
        request_id: UUID,
    ) -> Sequence[PlannedToolCall]:
        """Return bounded tool calls chosen from ``tools``."""
        ...

    async def compose(
        self,
        question: str,
        results: Sequence[ToolObservation],
        *,
        request_id: UUID,
    ) -> AssistantDraft:
        """Compose a summary grounded in the structured tool results."""
        ...


class DisabledAssistantProvider:
    """Default provider: refuses every call and performs no network I/O."""

    provider = "disabled"

    @property
    def enabled(self) -> bool:
        return False

    async def plan(
        self,
        question: str,
        tools: Sequence[ToolDescriptor],
        *,
        request_id: UUID,
    ) -> Sequence[PlannedToolCall]:
        raise AgentDisabledError("The assistant is not enabled.")

    async def compose(
        self,
        question: str,
        results: Sequence[ToolObservation],
        *,
        request_id: UUID,
    ) -> AssistantDraft:
        raise AgentDisabledError("The assistant is not enabled.")
