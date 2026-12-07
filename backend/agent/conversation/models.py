"""Structured answer of one read-only assistant query (CF-080).

The answer is built only from tool observations. ``sources`` and ``unknowns``
are therefore always derivable from stored rows and are never invented by a
provider.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from backend.agent.tools.base import SourceReference, ToolObservation, UnknownNotice

DISABLED_MESSAGE = "助手未启用：服务端尚未配置 AI provider。"
NO_RESULT_MESSAGE = "没有可用于回答的已存储记录。"


@dataclass(frozen=True, slots=True)
class AssistantAnswer:
    """The grounded answer returned to the caller."""

    request_id: UUID
    enabled: bool
    answer: str
    sources: tuple[SourceReference, ...]
    unknowns: tuple[UnknownNotice, ...]
    tool_names: tuple[str, ...]
    tool_observations: tuple[ToolObservation, ...] = ()
    provider: str | None = None
    model_id: str | None = None
