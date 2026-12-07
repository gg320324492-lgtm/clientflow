"""Deterministic lead extraction service tests (CF-051).

Every dependency is scripted: the mock gateway returns fixed payloads or fixed
errors, and the repository is an in-memory recorder. Nothing here needs a
network, a provider SDK or PostgreSQL.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest

from backend.leads.qualification.audit import AiCallOutcome, InMemoryAiAuditLog
from backend.leads.qualification.errors import (
    AiGatewayError,
    AiPermanentError,
    AiRateLimitedError,
    AiSchemaValidationError,
    AiTimeoutError,
    AiUnavailableError,
)
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.mock import (
    MockAiGateway,
    ScriptedExtractionCall,
    synthetic_extraction_payload,
)
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.schema import EXTRACTION_SCHEMA_V1
from backend.leads.qualification.service import (
    ContactSnapshot,
    LeadEventSnapshot,
    LeadExtractionService,
)
from backend.leads.qualification.summary import LEAD_SUMMARY_VERSION, SUMMARY_MAX_LENGTH

RAW_MARKER = "RAW-CUSTOMER-SECRET-MARKER"


class InMemoryRepository:
    """Append-only recorder keyed by tenant and lead."""

    def __init__(self) -> None:
        self.rows: dict[tuple[UUID, UUID], list[LeadExtractionResult]] = {}
        self.commits = 0

    async def next_version(self, tenant_id: UUID, lead_id: UUID) -> int:
        return len(self.rows.get((tenant_id, lead_id), ())) + 1

    async def save(self, result: LeadExtractionResult) -> None:
        self.rows.setdefault((result.tenant_id, result.lead_id), []).append(result)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadExtractionResult]:
        return tuple(self.rows.get((tenant_id, lead_id), ()))

    async def get_latest(self, tenant_id: UUID, lead_id: UUID) -> LeadExtractionResult | None:
        rows = self.rows.get((tenant_id, lead_id), ())
        return rows[-1] if rows else None


def _build_service(
    port: MockAiGateway,
    repository: InMemoryRepository,
    audit: InMemoryAiAuditLog,
    *,
    timeout_seconds: float = 30.0,
) -> AiGateway:
    return AiGateway(
        port,
        audit=audit,
        default_timeout_seconds=timeout_seconds,
    )


def _event(message: str = f"Synthetic request {RAW_MARKER}") -> LeadEventSnapshot:
    return LeadEventSnapshot(event_id=uuid4(), source="synthetic_form", message=message)


def _contact() -> ContactSnapshot:
    return ContactSnapshot(
        display_name="Synthetic Contact",
        company="Synthetic Demo Co",
        email="contact@example.test",
    )


async def _extract(
    *,
    port: MockAiGateway,
    repository: InMemoryRepository,
    audit: InMemoryAiAuditLog,
    tenant_id: UUID | None = None,
    lead_id: UUID | None = None,
    timeout_seconds: float | None = None,
) -> LeadExtractionResult:
    gateway = _build_service(port, repository, audit)
    service = LeadExtractionService(gateway, repository)
    return await service.extract(
        tenant_id=tenant_id or uuid4(),
        lead_id=lead_id or uuid4(),
        event=_event(),
        contact=_contact(),
        timeout_seconds=timeout_seconds,
    )


@pytest.mark.asyncio
async def test_successful_extraction_persists_fields_summary_and_audit() -> None:
    port = MockAiGateway.fixed(synthetic_extraction_payload())
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()

    record = await _extract(port=port, repository=repository, audit=audit)

    assert record.version == 1
    assert record.schema_version == EXTRACTION_SCHEMA_V1
    assert record.prompt_version == "mock-extraction-prompt.v1"
    assert record.extraction["contact_name"] == {
        "value": "Synthetic Contact",
        "confidence": 0.92,
    }
    assert record.extraction["key_needs"] == ["demo", "pricing information"]

    summary = record.summary
    assert "Synthetic Contact" in summary
    assert "Asked for a product demo" in summary
    assert len(summary) <= SUMMARY_MAX_LENGTH
    assert record.summary_strategy_version == LEAD_SUMMARY_VERSION

    # The summary must never echo raw customer text that the model did not
    # extract, nor prompt text.
    assert RAW_MARKER not in summary
    assert "联系人快照" not in summary

    assert len(audit.entries) == 1
    entry = audit.entries[0]
    assert entry.outcome is AiCallOutcome.SUCCEEDED
    assert entry.request_id == record.request_id
    assert entry.schema_version == EXTRACTION_SCHEMA_V1
    assert entry.error_category is None


@pytest.mark.asyncio
async def test_audit_entry_has_no_prompt_or_customer_fields() -> None:
    port = MockAiGateway.fixed(synthetic_extraction_payload())
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()

    await _extract(port=port, repository=repository, audit=audit)

    entry = audit.entries[0]
    field_names = {field.name for field in dataclasses.fields(entry)}
    assert "prompt" not in field_names
    assert "lead_text" not in field_names
    assert "message" not in field_names
    assert "extraction" not in field_names

    rendered = repr(entry)
    assert RAW_MARKER not in rendered
    assert "Synthetic request" not in rendered
    assert "Synthetic Contact" not in rendered


@pytest.mark.asyncio
async def test_schema_invalid_raises_and_persists_nothing() -> None:
    # ``confidence`` above 1.0 violates the versioned schema.
    port = MockAiGateway.fixed(synthetic_extraction_payload(confidence=1.5))
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()

    with pytest.raises(AiSchemaValidationError):
        await _extract(port=port, repository=repository, audit=audit)

    assert repository.rows == {}
    assert repository.commits == 0
    assert len(audit.entries) == 1
    assert audit.entries[0].outcome is AiCallOutcome.SCHEMA_INVALID
    assert audit.entries[0].error_category == AiSchemaValidationError.category


@pytest.mark.asyncio
async def test_timeout_propagates_and_persists_nothing() -> None:
    port = MockAiGateway(
        [ScriptedExtractionCall(payload=synthetic_extraction_payload(), delay_seconds=0.2)]
    )
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()

    with pytest.raises(AiTimeoutError):
        await _extract(
            port=port,
            repository=repository,
            audit=audit,
            timeout_seconds=0.01,
        )

    assert repository.rows == {}
    assert repository.commits == 0
    assert len(audit.entries) == 1
    assert audit.entries[0].outcome is AiCallOutcome.TIMEOUT


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (AiRateLimitedError("rate limited"), AiCallOutcome.RATE_LIMITED),
        (AiUnavailableError("provider unavailable"), AiCallOutcome.UNAVAILABLE),
        (AiPermanentError("permanent failure"), AiCallOutcome.FAILED),
    ],
)
async def test_other_gateway_errors_propagate(
    error: AiGatewayError,
    outcome: AiCallOutcome,
) -> None:
    port = MockAiGateway.fixed(error=error)
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()

    with pytest.raises(type(error)):
        await _extract(port=port, repository=repository, audit=audit)

    assert repository.rows == {}
    assert audit.entries[0].outcome is outcome
    assert audit.entries[0].error_category == error.category


@pytest.mark.asyncio
async def test_repeated_extraction_appends_new_versions() -> None:
    port = MockAiGateway.fixed(synthetic_extraction_payload())
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()
    tenant_id = uuid4()
    lead_id = uuid4()

    first = await _extract(
        port=port,
        repository=repository,
        audit=audit,
        tenant_id=tenant_id,
        lead_id=lead_id,
    )
    second = await _extract(
        port=port,
        repository=repository,
        audit=audit,
        tenant_id=tenant_id,
        lead_id=lead_id,
    )

    assert (first.version, second.version) == (1, 2)
    assert len(repository.rows[(tenant_id, lead_id)]) == 2
    assert repository.commits == 2


@pytest.mark.asyncio
async def test_results_are_invisible_across_tenants() -> None:
    port = MockAiGateway.fixed(synthetic_extraction_payload())
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()
    tenant_a = uuid4()
    tenant_b = uuid4()
    lead_id = uuid4()

    await _extract(
        port=port,
        repository=repository,
        audit=audit,
        tenant_id=tenant_a,
        lead_id=lead_id,
    )

    assert await repository.get_latest(tenant_b, lead_id) is None
    assert await repository.list_for_lead(tenant_b, lead_id) == ()


@pytest.mark.asyncio
async def test_summary_is_bounded_for_large_extractions() -> None:
    # 20 needs of 100 characters each exceed the summary bound on their own.
    long_needs = ["需求" * 50 for _ in range(20)]
    port = MockAiGateway.fixed(synthetic_extraction_payload(key_needs=long_needs))
    repository = InMemoryRepository()
    audit = InMemoryAiAuditLog()

    record = await _extract(port=port, repository=repository, audit=audit)

    assert len(record.summary) == SUMMARY_MAX_LENGTH
    assert record.summary.endswith("…")


def test_contact_snapshot_rejects_blank_display_name() -> None:
    with pytest.raises(ValueError):
        ContactSnapshot(display_name="   ")


def test_lead_event_snapshot_rejects_blank_text() -> None:
    with pytest.raises(ValueError):
        LeadEventSnapshot(event_id=uuid4(), source="synthetic_form", message="  ")
