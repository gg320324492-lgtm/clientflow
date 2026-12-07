"""Deterministic mock AI gateway for tests and local development (CF-050).

The mock never calls a network or a provider SDK. A test scripts each call's
outcome explicitly, so there is no random output and no dependence on model
behaviour. When the script is exhausted (and repetition is off) the mock
fails loudly: a missing script entry is a test bug, not an empty extraction.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from backend.leads.qualification.errors import AiGatewayError
from backend.leads.qualification.ports import (
    ExtractionRequest,
    ProviderExtractionResponse,
    TokenUsage,
)
from backend.leads.qualification.schema import EXTRACTION_SCHEMA_V1

SYNTHETIC_PROVIDER = "mock-ai"
SYNTHETIC_MODEL_ID = "mock-extraction-model"
SYNTHETIC_PROMPT_VERSION = "mock-extraction-prompt.v1"

DEFAULT_SYNTHETIC_USAGE = TokenUsage(input_tokens=120, output_tokens=48)


@dataclass(frozen=True, slots=True)
class ScriptedExtractionCall:
    """Exactly one of a payload or an error, plus optional simulated latency."""

    payload: Mapping[str, object] | None = None
    error: AiGatewayError | None = None
    delay_seconds: float = 0.0
    usage: TokenUsage | None = None

    def __post_init__(self) -> None:
        if (self.payload is None) == (self.error is None):
            raise ValueError("exactly one of payload or error must be set")
        if self.delay_seconds < 0:
            raise ValueError("delay_seconds must not be negative")


class MockAiGateway:
    """A scripted :class:`~backend.leads.qualification.ports.AiGatewayPort`."""

    def __init__(
        self,
        script: Iterable[ScriptedExtractionCall] = (),
        *,
        repeat_last: bool = False,
        provider: str = SYNTHETIC_PROVIDER,
        model_id: str = SYNTHETIC_MODEL_ID,
        prompt_version: str = SYNTHETIC_PROMPT_VERSION,
        usage: TokenUsage | None = DEFAULT_SYNTHETIC_USAGE,
    ) -> None:
        self._script = list(script)
        self._repeat_last = repeat_last
        self._provider = provider
        self._model_id = model_id
        self._prompt_version = prompt_version
        self._default_usage = usage
        self._index = 0
        self.requests: list[ExtractionRequest] = []

    @classmethod
    def fixed(
        cls,
        payload: Mapping[str, object] | None = None,
        *,
        error: AiGatewayError | None = None,
        usage: TokenUsage | None = DEFAULT_SYNTHETIC_USAGE,
    ) -> MockAiGateway:
        """Return a mock that answers every call with the same outcome."""
        script = [ScriptedExtractionCall(payload=payload, error=error, usage=usage)]
        return cls(script, repeat_last=True)

    async def extract_lead_fields(
        self,
        request: ExtractionRequest,
    ) -> ProviderExtractionResponse:
        self.requests.append(request)
        call = self._next_call()
        if call.delay_seconds:
            await asyncio.sleep(call.delay_seconds)
        if call.error is not None:
            raise call.error
        payload = call.payload
        if payload is None:  # pragma: no cover - guarded by __post_init__
            raise RuntimeError("scripted call has neither payload nor error")
        return ProviderExtractionResponse(
            payload=payload,
            provider=self._provider,
            model_id=self._model_id,
            prompt_version=self._prompt_version,
            usage=call.usage if call.usage is not None else self._default_usage,
        )

    def _next_call(self) -> ScriptedExtractionCall:
        if not self._script:
            raise RuntimeError("MockAiGateway has no scripted response")
        if self._index < len(self._script):
            call = self._script[self._index]
            self._index += 1
            return call
        if self._repeat_last:
            return self._script[-1]
        raise RuntimeError("MockAiGateway script is exhausted")


def synthetic_extraction_payload(**overrides: object) -> dict[str, object]:
    """Return a complete, valid v1 payload built from fixed synthetic values.

    Overrides let a test break one property while keeping the rest valid. The
    values are fictional; they never resemble real customer data.
    """
    payload: dict[str, object] = {
        "schema_version": EXTRACTION_SCHEMA_V1,
        "contact_name": {"value": "Synthetic Contact", "confidence": 0.92},
        "company": {"value": "Synthetic Demo Co", "confidence": 0.88},
        "intent": {"value": "Asked for a product demo", "confidence": 0.81},
        "key_needs": ["demo", "pricing information"],
        "budget_signal": {"value": None, "confidence": None},
        "timeline": {"value": "before the end of Q1", "confidence": 0.64},
        "confidence": 0.85,
    }
    payload.update(overrides)
    return payload
