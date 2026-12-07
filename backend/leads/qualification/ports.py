"""Provider-neutral AI gateway port (CF-050).

An adapter implements :class:`AiGatewayPort`; domain code depends only on this
protocol. The raw provider payload stays an unvalidated mapping here because
schema validation is the gateway's job: an adapter must never decide that
malformed output is acceptable, and it must never retry on its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from backend.leads.qualification.schema import EXTRACTION_SCHEMA_V1

DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_LEAD_TEXT_LENGTH = 20_000


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Provider-neutral token counts; ``None`` when the provider omits them."""

    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class ExtractionRequest:
    """One bounded extraction call.

    ``lead_text`` is untrusted data. It is handed to the adapter only and is
    never copied into an audit record.
    """

    request_id: UUID
    lead_text: str
    schema_version: str = EXTRACTION_SCHEMA_V1
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        if not self.lead_text.strip():
            raise ValueError("lead_text must not be blank")
        if len(self.lead_text) > MAX_LEAD_TEXT_LENGTH:
            raise ValueError(f"lead_text must be at most {MAX_LEAD_TEXT_LENGTH} characters")
        if not self.timeout_seconds > 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True, slots=True)
class ProviderExtractionResponse:
    """Raw adapter output plus the version metadata ADR-107 requires.

    ``payload`` is intentionally unvalidated. The gateway validates it against
    the requested schema before any caller sees it.
    """

    payload: Mapping[str, object]
    provider: str
    model_id: str
    prompt_version: str
    usage: TokenUsage | None = None


@runtime_checkable
class AiGatewayPort(Protocol):
    """A provider adapter must implement exactly this method."""

    async def extract_lead_fields(
        self,
        request: ExtractionRequest,
    ) -> ProviderExtractionResponse:
        """Call the model once and return its raw structured output.

        Implementations must raise an :class:`~backend.leads.qualification.errors.AiGatewayError`
        subclass for timeouts, rate limits, unavailability and permanent
        failures. They must not retry and must not repair output: those
        policies belong to the gateway and its callers.
        """
        ...
