"""Validating, audited AI gateway facade (CF-050).

The gateway is the only place that turns an adapter response into a typed
extraction. It owns four policies:

* the deadline (``asyncio.timeout``), so a hung adapter cannot hang a run;
* schema validation, so malformed or unknown fields never reach a caller;
* error classification, so every failure is typed and none becomes an empty
  result;
* one audit entry per call, with no prompt or customer data.

Provider adapter selection is not part of this card. Only the deterministic
mock exists; a real adapter can be added later behind the same port.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import ValidationError

from backend.leads.qualification.audit import (
    AiAuditSink,
    AiCallAuditEntry,
    AiCallOutcome,
)
from backend.leads.qualification.errors import (
    AiErrorCategory,
    AiGatewayError,
    AiSchemaValidationError,
    AiTimeoutError,
)
from backend.leads.qualification.ports import (
    DEFAULT_TIMEOUT_SECONDS,
    AiGatewayPort,
    ExtractionRequest,
    ProviderExtractionResponse,
    TokenUsage,
)
from backend.leads.qualification.schema import (
    EXTRACTION_SCHEMA_V1,
    SUPPORTED_EXTRACTION_SCHEMA_VERSIONS,
    LeadExtractionV1,
    UnknownExtractionSchemaVersionError,
    validate_extraction_payload,
)

_OUTCOME_BY_CATEGORY: dict[AiErrorCategory, AiCallOutcome] = {
    AiErrorCategory.SCHEMA_INVALID: AiCallOutcome.SCHEMA_INVALID,
    AiErrorCategory.TIMEOUT: AiCallOutcome.TIMEOUT,
    AiErrorCategory.RATE_LIMITED: AiCallOutcome.RATE_LIMITED,
    AiErrorCategory.UNAVAILABLE: AiCallOutcome.UNAVAILABLE,
    AiErrorCategory.PERMANENT: AiCallOutcome.FAILED,
}


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    """A validated extraction plus the version metadata it was produced with.

    This is the snapshot a later card persists into ``QualificationResult``
    (model provider, model version, prompt version, schema version, usage).
    """

    request_id: UUID
    extraction: LeadExtractionV1
    provider: str
    model_id: str
    prompt_version: str
    schema_version: str
    latency_ms: int
    usage: TokenUsage | None = None

    def as_snapshot(self) -> dict[str, object]:
        """Return a JSON-safe record, with no prompt or source text."""
        return {
            "request_id": str(self.request_id),
            "provider": self.provider,
            "model_id": self.model_id,
            "prompt_version": self.prompt_version,
            "schema_version": self.schema_version,
            "latency_ms": self.latency_ms,
            "usage": None
            if self.usage is None
            else {
                "input_tokens": self.usage.input_tokens,
                "output_tokens": self.usage.output_tokens,
            },
            "extraction": self.extraction.model_dump(mode="json"),
        }


class AiGateway:
    """Validate, classify and audit one provider port."""

    def __init__(
        self,
        port: AiGatewayPort,
        *,
        audit: AiAuditSink,
        default_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not default_timeout_seconds > 0:
            raise ValueError("default_timeout_seconds must be positive")
        self._port = port
        self._audit = audit
        self._default_timeout_seconds = default_timeout_seconds

    async def extract_lead_fields(
        self,
        lead_text: str,
        *,
        request_id: UUID | None = None,
        schema_version: str = EXTRACTION_SCHEMA_V1,
        timeout_seconds: float | None = None,
    ) -> ExtractionResult:
        """Extract one lead's fields, or raise a typed :class:`AiGatewayError`.

        Every call -- success or failure -- produces exactly one audit entry.
        A failure never returns an empty extraction.
        """
        if schema_version not in SUPPORTED_EXTRACTION_SCHEMA_VERSIONS:
            raise UnknownExtractionSchemaVersionError(schema_version)

        effective_timeout = (
            self._default_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        if not effective_timeout > 0:
            raise ValueError("timeout_seconds must be positive")

        request = ExtractionRequest(
            request_id=request_id if request_id is not None else uuid4(),
            lead_text=lead_text,
            schema_version=schema_version,
            timeout_seconds=effective_timeout,
        )
        started_at = datetime.now(UTC)
        started = time.perf_counter()

        try:
            async with asyncio.timeout(effective_timeout):
                response = await self._port.extract_lead_fields(request)
        except TimeoutError:
            error = AiTimeoutError(
                "AI provider call timed out.",
                request_id=request.request_id,
                schema_version=request.schema_version,
            )
            await self._record(
                request,
                started_at,
                outcome=AiCallOutcome.TIMEOUT,
                latency_ms=_elapsed_ms(started),
                error_category=error.category,
            )
            raise error from None
        except AiGatewayError as error:
            await self._record(
                request,
                started_at,
                outcome=_OUTCOME_BY_CATEGORY[error.category],
                latency_ms=_elapsed_ms(started),
                error_category=error.category,
            )
            raise
        except Exception:
            # An adapter bug is not a model result. Record it and re-raise so
            # the failure is visible instead of becoming an empty extraction.
            await self._record(
                request,
                started_at,
                outcome=AiCallOutcome.INTERNAL_ERROR,
                latency_ms=_elapsed_ms(started),
            )
            raise

        latency_ms = _elapsed_ms(started)
        try:
            extraction = validate_extraction_payload(
                response.payload,
                schema_version=request.schema_version,
            )
        except ValidationError as validation_error:
            schema_error = AiSchemaValidationError.from_validation_error(
                validation_error,
                request_id=request.request_id,
                schema_version=request.schema_version,
            )
            await self._record(
                request,
                started_at,
                outcome=AiCallOutcome.SCHEMA_INVALID,
                latency_ms=latency_ms,
                error_category=schema_error.category,
                response=response,
            )
            raise schema_error from None

        await self._record(
            request,
            started_at,
            outcome=AiCallOutcome.SUCCEEDED,
            latency_ms=latency_ms,
            response=response,
        )
        return ExtractionResult(
            request_id=request.request_id,
            extraction=extraction,
            provider=response.provider,
            model_id=response.model_id,
            prompt_version=response.prompt_version,
            schema_version=extraction.schema_version,
            latency_ms=latency_ms,
            usage=response.usage,
        )

    async def _record(
        self,
        request: ExtractionRequest,
        started_at: datetime,
        *,
        outcome: AiCallOutcome,
        latency_ms: int,
        error_category: AiErrorCategory | None = None,
        response: ProviderExtractionResponse | None = None,
    ) -> None:
        usage = response.usage if response is not None else None
        await self._audit.record(
            AiCallAuditEntry(
                request_id=request.request_id,
                schema_version=request.schema_version,
                outcome=outcome,
                latency_ms=latency_ms,
                started_at=started_at,
                timeout_seconds=request.timeout_seconds,
                provider=response.provider if response is not None else None,
                model_id=response.model_id if response is not None else None,
                prompt_version=response.prompt_version if response is not None else None,
                error_category=error_category,
                input_tokens=usage.input_tokens if usage is not None else None,
                output_tokens=usage.output_tokens if usage is not None else None,
            )
        )


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000)))
