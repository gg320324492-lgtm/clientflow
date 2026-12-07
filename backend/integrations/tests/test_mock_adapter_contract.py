"""Contract tests executed against the in-memory CRM adapter (CF-030)."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime

import pytest

from backend.integrations.contracts import (
    CanonicalContact,
    ConnectionStatus,
    ContactMatchCriteria,
    ContactMatchStatus,
    ContactRecord,
    ContactUpsertMapping,
    CrmAmbiguousMatchError,
    CrmAuthError,
    CrmCapability,
    CrmErrorCategory,
    CrmMappingError,
    CrmNotFoundError,
    CrmOperation,
    CrmOutcomeUnknownError,
    CrmPermanentError,
    CrmRateLimitError,
    CrmTransientError,
    CrmWebhookEventType,
    OwnerMapping,
    PipelineMapping,
    UpsertAction,
)
from backend.integrations.mock import SYNTHETIC_CONTACTS, MockCrmAdapter


@pytest.fixture
def adapter() -> MockCrmAdapter:
    return MockCrmAdapter(contacts=SYNTHETIC_CONTACTS, latency_ms=7)


def _webhook_payload(
    event_type: str = "ContactCreate",
    **data_overrides: object,
) -> dict[str, object]:
    data: dict[str, object] = {
        "id": "mock-contact-9001",
        "name": "Synthetic Webhook Contact",
        "email": "webhook@example.invalid",
        "phone": "+15550009001",
        "company": "Synthetic Webhook Co",
        "changedFields": ["email"],
        # Unknown provider keys must stay inside the adapter boundary.
        "customFields": {"favouriteColour": "chartreuse"},
    }
    data.update(data_overrides)
    return {
        "type": event_type,
        "eventId": "evt-0001",
        "occurredAt": "2026-12-06T12:00:00+00:00",
        "locationId": "mock-account-777",
        "data": data,
    }


async def test_connection_test_returns_configured_status(adapter: MockCrmAdapter) -> None:
    result = await adapter.test_connection()

    assert result.status is ConnectionStatus.CONNECTED
    assert result.latency_ms == 7
    assert result.checked_at.tzinfo is not None


async def test_account_context_exposes_neutral_capabilities(adapter: MockCrmAdapter) -> None:
    account = await adapter.get_account_context()

    assert account.external_account_id == "mock-account-001"
    assert account.supports(CrmCapability.CONTACT_UPSERT)
    assert account.supports(CrmCapability.WEBHOOK_NORMALIZATION)
    assert set(account.__dataclass_fields__) == {
        "external_account_id",
        "display_name",
        "timezone",
        "capabilities",
    }


async def test_search_contact_matches_normalized_email(adapter: MockCrmAdapter) -> None:
    result = await adapter.search_contact(ContactMatchCriteria(email="  ADA@Example.INVALID "))

    assert result.status is ContactMatchStatus.FOUND
    assert len(result.matches) == 1
    assert result.matches[0].external_id == "mock-contact-1001"


async def test_search_contact_matches_formatted_phone(adapter: MockCrmAdapter) -> None:
    result = await adapter.search_contact(ContactMatchCriteria(phone="+1 (555) 000-1002"))

    assert result.status is ContactMatchStatus.FOUND
    assert result.matches[0].external_id == "mock-contact-1002"


async def test_search_contact_returns_not_found(adapter: MockCrmAdapter) -> None:
    result = await adapter.search_contact(ContactMatchCriteria(email="nobody@example.invalid"))

    assert result.status is ContactMatchStatus.NOT_FOUND
    assert result.matches == ()


async def test_search_contact_reports_ambiguity() -> None:
    duplicated = (
        ContactRecord(
            external_id="mock-contact-2001",
            full_name="Synthetic Duplicate One",
            email="duplicate@example.invalid",
        ),
        ContactRecord(
            external_id="mock-contact-2002",
            full_name="Synthetic Duplicate Two",
            email="duplicate@example.invalid",
        ),
    )
    adapter = MockCrmAdapter(contacts=duplicated)

    result = await adapter.search_contact(ContactMatchCriteria(email="duplicate@example.invalid"))

    assert result.status is ContactMatchStatus.AMBIGUOUS
    assert [record.external_id for record in result.matches] == [
        "mock-contact-2001",
        "mock-contact-2002",
    ]


async def test_upsert_creates_then_updates_a_canonical_contact(adapter: MockCrmAdapter) -> None:
    created = await adapter.upsert_contact(
        CanonicalContact(
            full_name="Synthetic New Contact",
            email="new@example.invalid",
            phone="+15550003001",
            company="Synthetic New Co",
        )
    )

    assert created.action is UpsertAction.CREATED
    assert created.contact.external_id.startswith("mock-contact-")
    assert set(created.contact.__dataclass_fields__) == {
        "external_id",
        "full_name",
        "email",
        "phone",
        "company",
        "owner_external_id",
        "pipeline_external_id",
        "pipeline_stage_external_id",
        "source",
        "custom_fields",
    }

    updated = await adapter.upsert_contact(
        CanonicalContact(
            full_name="Synthetic New Contact",
            email="new@example.invalid",
            company="Synthetic Renamed Co",
        )
    )

    assert updated.action is UpsertAction.UPDATED
    assert updated.contact.external_id == created.contact.external_id
    assert updated.contact.company == "Synthetic Renamed Co"

    unchanged = await adapter.upsert_contact(
        CanonicalContact(
            full_name="Synthetic New Contact",
            email="new@example.invalid",
            company="Synthetic Renamed Co",
        )
    )

    assert unchanged.action is UpsertAction.UNCHANGED


async def test_upsert_applies_owner_and_pipeline_mapping(adapter: MockCrmAdapter) -> None:
    result = await adapter.upsert_contact(
        CanonicalContact(full_name="Synthetic Mapped", email="mapped@example.invalid"),
        ContactUpsertMapping(
            owner=OwnerMapping(owner_key="owner-alpha", external_owner_id="mock-owner-9"),
            pipeline=PipelineMapping(
                stage_key="qualified",
                external_pipeline_id="mock-pipeline-2",
                external_stage_id="mock-stage-qualified",
            ),
        ),
    )

    assert result.contact.owner_external_id == "mock-owner-9"
    assert result.contact.pipeline_external_id == "mock-pipeline-2"
    assert result.contact.pipeline_stage_external_id == "mock-stage-qualified"


async def test_upsert_refuses_ambiguous_match() -> None:
    adapter = MockCrmAdapter(
        contacts=(
            ContactRecord(
                external_id="mock-contact-2001",
                full_name="Synthetic Duplicate One",
                email="duplicate@example.invalid",
            ),
            ContactRecord(
                external_id="mock-contact-2002",
                full_name="Synthetic Duplicate Two",
                email="duplicate@example.invalid",
            ),
        )
    )

    with pytest.raises(CrmAmbiguousMatchError) as caught:
        await adapter.upsert_contact(
            CanonicalContact(full_name="Third", email="duplicate@example.invalid")
        )

    assert isinstance(caught.value, CrmMappingError)
    assert caught.value.category is CrmErrorCategory.AMBIGUOUS_MATCH
    assert caught.value.operation is CrmOperation.UPSERT_CONTACT


async def test_assign_owner_returns_confirmed_mapping(adapter: MockCrmAdapter) -> None:
    result = await adapter.assign_owner(
        "mock-contact-1001",
        OwnerMapping(owner_key="owner-alpha", external_owner_id="mock-owner-7"),
    )

    assert result.contact.owner_external_id == "mock-owner-7"
    assert result.mapping.external_owner_id == "mock-owner-7"


async def test_assign_owner_missing_contact_is_not_found(adapter: MockCrmAdapter) -> None:
    with pytest.raises(CrmNotFoundError) as caught:
        await adapter.assign_owner(
            "missing-contact",
            OwnerMapping(owner_key="owner-alpha", external_owner_id="mock-owner-7"),
        )

    assert caught.value.operation is CrmOperation.ASSIGN_OWNER


async def test_update_pipeline_returns_confirmed_placement(adapter: MockCrmAdapter) -> None:
    mapping = PipelineMapping(
        stage_key="won",
        external_pipeline_id="mock-pipeline-1",
        external_stage_id="mock-stage-won",
    )

    result = await adapter.update_pipeline("mock-contact-1002", mapping)

    assert result.record_external_id == "mock-contact-1002"
    assert result.contact.pipeline_stage_external_id == "mock-stage-won"
    assert result.mapping == mapping


async def test_update_pipeline_missing_record_is_not_found(adapter: MockCrmAdapter) -> None:
    mapping = PipelineMapping(
        stage_key="won",
        external_pipeline_id="mock-pipeline-1",
        external_stage_id="mock-stage-won",
    )

    with pytest.raises(CrmNotFoundError) as caught:
        await adapter.update_pipeline("missing-record", mapping)

    assert caught.value.operation is CrmOperation.UPDATE_PIPELINE


async def test_normalize_webhook_returns_canonical_event_without_raw_payload(
    adapter: MockCrmAdapter,
) -> None:
    event = await adapter.normalize_webhook(_webhook_payload())

    assert event.event_type is CrmWebhookEventType.CONTACT_CREATED
    assert event.event_id == "evt-0001"
    assert event.external_account_id == "mock-account-777"
    assert event.occurred_at == datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    assert event.contact is not None
    assert event.contact.full_name == "Synthetic Webhook Contact"
    assert event.contact.external_id == "mock-contact-9001"
    assert event.changed_fields == ("email",)

    serialized = json.dumps(asdict(event), default=str)
    assert "customFields" not in serialized
    assert "chartreuse" not in serialized


async def test_normalize_webhook_handles_delete_without_contact_body(
    adapter: MockCrmAdapter,
) -> None:
    payload = _webhook_payload("ContactDelete", id="mock-contact-9002")
    payload["data"] = {"id": "mock-contact-9002"}

    event = await adapter.normalize_webhook(payload)

    assert event.event_type is CrmWebhookEventType.CONTACT_DELETED
    assert event.external_contact_id == "mock-contact-9002"
    assert event.contact is None


async def test_normalize_webhook_handles_pipeline_change(adapter: MockCrmAdapter) -> None:
    payload = _webhook_payload(
        "OpportunityStageChange",
        pipelineId="mock-pipeline-1",
        stageId="mock-stage-won",
        changedFields=["stageId"],
    )

    event = await adapter.normalize_webhook(payload)

    assert event.event_type is CrmWebhookEventType.PIPELINE_CHANGED
    assert event.pipeline_external_id == "mock-pipeline-1"
    assert event.pipeline_stage_external_id == "mock-stage-won"
    assert event.external_contact_id == "mock-contact-9001"


async def test_normalize_webhook_rejects_unsupported_event(adapter: MockCrmAdapter) -> None:
    payload = _webhook_payload("InvoicePaid")

    with pytest.raises(CrmPermanentError) as caught:
        await adapter.normalize_webhook(payload)

    assert caught.value.category is CrmErrorCategory.PERMANENT
    assert "InvoicePaid" not in str(caught.value)


async def test_normalize_webhook_rejects_malformed_payload(adapter: MockCrmAdapter) -> None:
    with pytest.raises(CrmMappingError):
        await adapter.normalize_webhook({"type": "ContactCreate"})
    with pytest.raises(CrmMappingError):
        await adapter.normalize_webhook({**_webhook_payload(), "data": "not-an-object"})
    with pytest.raises(CrmMappingError):
        await adapter.normalize_webhook({**_webhook_payload(), "occurredAt": "2026-12-06T12:00:00"})


async def test_injected_failures_surface_as_neutral_categories() -> None:
    adapter = MockCrmAdapter(
        contacts=SYNTHETIC_CONTACTS,
        failures={
            CrmOperation.TEST_CONNECTION: CrmAuthError("credentials expired"),
            CrmOperation.SEARCH_CONTACT: CrmRateLimitError("quota", retry_after_seconds=10),
            CrmOperation.UPSERT_CONTACT: CrmOutcomeUnknownError("write unconfirmed"),
            CrmOperation.NORMALIZE_WEBHOOK: CrmTransientError("provider unavailable"),
        },
    )

    with pytest.raises(CrmAuthError):
        await adapter.test_connection()
    with pytest.raises(CrmRateLimitError) as rate_limited:
        await adapter.search_contact(ContactMatchCriteria(email="ada@example.invalid"))
    assert rate_limited.value.as_details()["retry_after_seconds"] == 10
    with pytest.raises(CrmOutcomeUnknownError) as unknown:
        await adapter.upsert_contact(CanonicalContact(full_name="Synthetic"))
    assert unknown.value.retryable is False
    with pytest.raises(CrmTransientError):
        await adapter.normalize_webhook(_webhook_payload())
