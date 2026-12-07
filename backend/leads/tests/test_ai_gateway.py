"""AI gateway tests (CF-050).

Covers the four required failure classes (schema-invalid, timeout, rate
limited, unavailable), deterministic scripted responses, audit contents and
the guarantee that no prompt or customer value reaches an audit record or an
error message.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict
from typing import cast
from uuid import UUID

import pytest

from backend.leads.qualification import (
    EXTRACTION_SCHEMA_V1,
    AiCallOutcome,
    AiErrorCategory,
    AiGateway,
    AiGatewayPort,
    AiPermanentError,
    AiRateLimitedError,
    AiSchemaValidationError,
    AiTimeoutError,
    AiUnavailableError,
    ExtractionRequest,
    InMemoryAiAuditLog,
    MockAiGateway,
    ProviderExtractionResponse,
    ScriptedExtractionCall,
    UnknownExtractionSchemaVersionError,
    synthetic_extraction_payload,
)

REQUEST_ID = UUID("00000000-0000-0000-0000-000000000001")
LEAD_TEXT = "Synthetic enquiry from Ada Example (ada@example.invalid) about a demo."

AUDIT_FIELDS = {
    "request_id",
    "schema_version",
    "outcome",
    "latency_ms",
    "started_at",
    "timeout_seconds",
    "provider",
    "model_id",
    "prompt_version",
    "error_category",
    "input_tokens",
    "output_tokens",
}


def _gateway(mock: MockAiGateway, *, audit: InMemoryAiAuditLog | None = None) -> AiGateway:
    return AiGateway(mock, audit=audit if audit is not None else InMemoryAiAuditLog())


class _RawPayloadPort:
    """Returns an arbitrary object so the gateway must classify malformed output."""

    def __init__(self, payload: object) -> None:
        self._payload = payload
        self.requests: list[ExtractionRequest] = []

    async def extract_lead_fields(self, request: ExtractionRequest) -> ProviderExtractionResponse:
        self.requests.append(request)
        return ProviderExtractionResponse(
            payload=cast(Mapping[str, object], self._payload),
            provider="stub-provider",
            model_id="stub-model",
            prompt_version="stub-prompt.v1",
        )


class _ExplodingPort:
    async def extract_lead_fields(self, request: ExtractionRequest) -> ProviderExtractionResponse:
        raise RuntimeError("adapter bug")


def test_mock_satisfies_the_port_protocol() -> None:
    assert isinstance(MockAiGateway(), AiGatewayPort)


async def test_successful_extraction_returns_typed_result_and_audit() -> None:
    audit = InMemoryAiAuditLog()
    mock = MockAiGateway.fixed(synthetic_extraction_payload())
    gateway = _gateway(mock, audit=audit)

    result = await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    assert result.request_id == REQUEST_ID
    assert result.extraction.contact_name.value == "Synthetic Contact"
    assert result.provider == "mock-ai"
    assert result.model_id == "mock-extraction-model"
    assert result.prompt_version == "mock-extraction-prompt.v1"
    assert result.schema_version == EXTRACTION_SCHEMA_V1
    assert result.latency_ms >= 0
    assert result.usage is not None
    assert result.usage.input_tokens == 120
    assert result.usage.output_tokens == 48
    assert mock.requests[0].request_id == REQUEST_ID

    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.SUCCEEDED
    assert entry.error_category is None
    assert entry.request_id == REQUEST_ID
    assert entry.schema_version == EXTRACTION_SCHEMA_V1
    assert entry.provider == "mock-ai"
    assert entry.model_id == "mock-extraction-model"
    assert entry.prompt_version == "mock-extraction-prompt.v1"
    assert entry.input_tokens == 120
    assert entry.output_tokens == 48
    assert entry.succeeded is True


async def test_snapshot_records_model_prompt_and_schema_versions() -> None:
    gateway = _gateway(MockAiGateway.fixed(synthetic_extraction_payload()))

    result = await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)
    snapshot = result.as_snapshot()

    assert snapshot["provider"] == "mock-ai"
    assert snapshot["model_id"] == "mock-extraction-model"
    assert snapshot["prompt_version"] == "mock-extraction-prompt.v1"
    assert snapshot["schema_version"] == EXTRACTION_SCHEMA_V1
    assert snapshot["request_id"] == str(REQUEST_ID)
    extraction = snapshot["extraction"]
    assert isinstance(extraction, dict)
    assert extraction["contact_name"] == {"value": "Synthetic Contact", "confidence": 0.92}


async def test_repeated_runs_with_the_same_script_are_identical() -> None:
    snapshots: list[dict[str, object]] = []
    for _ in range(3):
        gateway = _gateway(MockAiGateway.fixed(synthetic_extraction_payload()))
        result = await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)
        snapshot = result.as_snapshot()
        snapshot.pop("latency_ms")
        snapshots.append(snapshot)

    assert snapshots[0] == snapshots[1] == snapshots[2]


async def test_scripted_calls_follow_a_fixed_order() -> None:
    audit = InMemoryAiAuditLog()
    mock = MockAiGateway(
        [
            ScriptedExtractionCall(
                payload=synthetic_extraction_payload(
                    company={"value": "First Synthetic Co", "confidence": 0.9}
                )
            ),
            ScriptedExtractionCall(error=AiRateLimitedError("AI provider rate limit reached.")),
            ScriptedExtractionCall(
                payload=synthetic_extraction_payload(
                    company={"value": "Third Synthetic Co", "confidence": 0.9}
                )
            ),
        ]
    )
    gateway = _gateway(mock, audit=audit)

    first = await gateway.extract_lead_fields(LEAD_TEXT, request_id=UUID(int=1))
    with pytest.raises(AiRateLimitedError):
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=UUID(int=2))
    third = await gateway.extract_lead_fields(LEAD_TEXT, request_id=UUID(int=3))

    assert first.extraction.company.value == "First Synthetic Co"
    assert third.extraction.company.value == "Third Synthetic Co"
    assert [entry.outcome for entry in audit.entries] == [
        AiCallOutcome.SUCCEEDED,
        AiCallOutcome.RATE_LIMITED,
        AiCallOutcome.SUCCEEDED,
    ]

    with pytest.raises(RuntimeError, match="exhausted"):
        await gateway.extract_lead_fields(LEAD_TEXT)
    last_entry = audit.latest()
    assert last_entry is not None
    assert last_entry.outcome is AiCallOutcome.INTERNAL_ERROR


async def test_malformed_output_is_classified_as_schema_invalid() -> None:
    audit = InMemoryAiAuditLog()
    payload = synthetic_extraction_payload(
        company={"value": "Synthetic Co", "confidence": 0.8, "customer_token": "SENTINEL-VALUE"}
    )
    gateway = _gateway(MockAiGateway.fixed(payload), audit=audit)

    with pytest.raises(AiSchemaValidationError) as info:
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    assert info.value.category is AiErrorCategory.SCHEMA_INVALID
    assert info.value.retryable is True
    assert info.value.request_id == REQUEST_ID
    assert info.value.schema_version == EXTRACTION_SCHEMA_V1
    assert "SENTINEL-VALUE" not in str(info.value)

    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.SCHEMA_INVALID
    assert entry.error_category is AiErrorCategory.SCHEMA_INVALID
    assert entry.provider == "mock-ai"


@pytest.mark.parametrize("payload", ["not-json", ["a", "b"], 42])
async def test_non_object_output_is_classified_as_schema_invalid(payload: object) -> None:
    audit = InMemoryAiAuditLog()
    gateway = AiGateway(_RawPayloadPort(payload), audit=audit)

    with pytest.raises(AiSchemaValidationError):
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    last_entry = audit.latest()
    assert last_entry is not None
    assert last_entry.outcome is AiCallOutcome.SCHEMA_INVALID


async def test_hung_provider_is_classified_as_timeout() -> None:
    audit = InMemoryAiAuditLog()
    mock = MockAiGateway(
        [ScriptedExtractionCall(payload=synthetic_extraction_payload(), delay_seconds=10)]
    )
    gateway = _gateway(mock, audit=audit)

    with pytest.raises(AiTimeoutError) as info:
        await gateway.extract_lead_fields(
            LEAD_TEXT,
            request_id=REQUEST_ID,
            timeout_seconds=0.05,
        )

    assert info.value.category is AiErrorCategory.TIMEOUT
    assert info.value.retryable is True
    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.TIMEOUT
    assert entry.error_category is AiErrorCategory.TIMEOUT
    assert entry.timeout_seconds == 0.05


async def test_adapter_raised_timeout_is_preserved() -> None:
    error = AiTimeoutError("AI provider call timed out.")
    gateway = _gateway(MockAiGateway.fixed(error=error))

    with pytest.raises(AiTimeoutError) as info:
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    assert info.value is error


async def test_rate_limit_is_classified_and_retry_after_is_kept() -> None:
    audit = InMemoryAiAuditLog()
    gateway = _gateway(
        MockAiGateway.fixed(
            error=AiRateLimitedError(
                "AI provider rate limit reached.",
                retry_after_seconds=2.5,
            )
        ),
        audit=audit,
    )

    with pytest.raises(AiRateLimitedError) as info:
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    assert info.value.category is AiErrorCategory.RATE_LIMITED
    assert info.value.retryable is True
    assert info.value.retry_after_seconds == 2.5
    assert info.value.as_details()["retry_after_seconds"] == 2.5

    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.RATE_LIMITED
    assert entry.error_category is AiErrorCategory.RATE_LIMITED


async def test_unavailable_provider_is_classified_and_retryable() -> None:
    audit = InMemoryAiAuditLog()
    gateway = _gateway(
        MockAiGateway.fixed(error=AiUnavailableError("AI provider is unavailable.")),
        audit=audit,
    )

    with pytest.raises(AiUnavailableError) as info:
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    assert info.value.category is AiErrorCategory.UNAVAILABLE
    assert info.value.retryable is True
    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.UNAVAILABLE


async def test_permanent_failure_is_not_retryable() -> None:
    audit = InMemoryAiAuditLog()
    gateway = _gateway(
        MockAiGateway.fixed(error=AiPermanentError("AI model configuration is invalid.")),
        audit=audit,
    )

    with pytest.raises(AiPermanentError) as info:
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    assert info.value.retryable is False
    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.FAILED
    assert entry.error_category is AiErrorCategory.PERMANENT


async def test_unexpected_adapter_error_is_recorded_and_reraised() -> None:
    audit = InMemoryAiAuditLog()
    gateway = AiGateway(_ExplodingPort(), audit=audit)

    with pytest.raises(RuntimeError, match="adapter bug"):
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    entry = audit.latest()
    assert entry is not None
    assert entry.outcome is AiCallOutcome.INTERNAL_ERROR
    assert entry.error_category is None


async def test_unknown_schema_version_never_calls_the_provider() -> None:
    audit = InMemoryAiAuditLog()
    mock = MockAiGateway.fixed(synthetic_extraction_payload())
    gateway = _gateway(mock, audit=audit)

    with pytest.raises(UnknownExtractionSchemaVersionError):
        await gateway.extract_lead_fields(
            LEAD_TEXT,
            schema_version="lead_extraction.v99",
        )

    assert mock.requests == []
    assert audit.entries == ()


async def test_default_timeout_is_recorded_in_the_audit_entry() -> None:
    audit = InMemoryAiAuditLog()
    gateway = AiGateway(
        MockAiGateway.fixed(synthetic_extraction_payload()),
        audit=audit,
        default_timeout_seconds=12.0,
    )

    await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    entry = audit.latest()
    assert entry is not None
    assert entry.timeout_seconds == 12.0


async def test_audit_entries_hold_no_prompt_or_customer_data() -> None:
    audit = InMemoryAiAuditLog()
    bad_payload = synthetic_extraction_payload(
        company={"value": "Synthetic Co", "confidence": 0.8, "customer_token": "SENTINEL-TOKEN"}
    )
    mock = MockAiGateway(
        [
            ScriptedExtractionCall(payload=bad_payload),
            ScriptedExtractionCall(payload=synthetic_extraction_payload()),
        ]
    )
    gateway = _gateway(mock, audit=audit)

    with pytest.raises(AiSchemaValidationError) as info:
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)
    await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    serialized = json.dumps([asdict(entry) for entry in audit.entries], default=str)
    for secret in (LEAD_TEXT, "Ada Example", "ada@example.invalid", "SENTINEL-TOKEN"):
        assert secret not in serialized
        assert secret not in str(info.value)


async def test_audit_entry_has_a_fixed_safe_field_set() -> None:
    audit = InMemoryAiAuditLog()
    gateway = _gateway(MockAiGateway.fixed(synthetic_extraction_payload()), audit=audit)

    await gateway.extract_lead_fields(LEAD_TEXT, request_id=REQUEST_ID)

    entry = audit.latest()
    assert entry is not None
    assert set(asdict(entry)) == AUDIT_FIELDS


async def test_in_memory_audit_log_is_bounded() -> None:
    audit = InMemoryAiAuditLog(max_entries=2)
    gateway = _gateway(MockAiGateway.fixed(synthetic_extraction_payload()), audit=audit)

    for index in range(3):
        await gateway.extract_lead_fields(LEAD_TEXT, request_id=UUID(int=index))

    assert len(audit.entries) == 2
    last_entry = audit.latest()
    assert last_entry is not None
    assert last_entry.request_id == UUID(int=2)
