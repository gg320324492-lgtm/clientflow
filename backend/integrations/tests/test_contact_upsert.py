"""联系人 upsert、幂等与台账顺序（CF-033）。

全部使用合成联系人和 mock adapter；不访问数据库、网络或真实 CRM。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

import pytest

from backend.integrations.contacts.mapping import (
    DEFAULT_CONTACT_MAPPING,
    ContactMappingError,
    ContactSource,
)
from backend.integrations.contacts.models import CrmContactRecord
from backend.integrations.contacts.service import (
    ContactSourceNotFoundError,
    ContactSyncState,
    ContactUpsertInFlightError,
    ContactUpsertService,
)
from backend.integrations.contacts.sources import ContactSourceSnapshot
from backend.integrations.contracts.dto import CustomFieldValue, UpsertAction
from backend.integrations.contracts.errors import CrmAdapterError, CrmOutcomeUnknownError
from backend.integrations.contracts.operations import CrmOperation
from backend.integrations.mock.adapter import MockCrmAdapter
from backend.workflows.operations.models import ExternalOperationState
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.tests.fakes import FakeOperationRepository

TENANT = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT = UUID("22222222-2222-4222-8222-222222222222")
CONTACT = UUID("33333333-3333-4333-8333-333333333333")
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


class InMemoryContactSourceRepository:
    """按租户保存联系人快照。"""

    def __init__(self) -> None:
        self._contacts: dict[tuple[UUID, UUID], ContactSourceSnapshot] = {}

    def add(self, tenant_id: UUID, snapshot: ContactSourceSnapshot) -> None:
        self._contacts[(tenant_id, snapshot.contact_id)] = snapshot

    async def get(
        self,
        tenant_id: UUID,
        contact_id: UUID,
    ) -> ContactSourceSnapshot | None:
        return self._contacts.get((tenant_id, contact_id))


class InMemoryCrmContactRecordRepository:
    """内存版外部记录映射表，便于断言重复同步不会多写。"""

    def __init__(self) -> None:
        self.records: list[CrmContactRecord] = []
        self.commits = 0

    async def get_by_contact(
        self,
        tenant_id: UUID,
        provider: str,
        contact_id: UUID,
        *,
        for_update: bool = False,
    ) -> CrmContactRecord | None:
        for record in self.records:
            if (
                record.tenant_id == tenant_id
                and record.provider == provider
                and record.contact_id == contact_id
            ):
                return record
        return None

    async def get_by_external_id(
        self,
        tenant_id: UUID,
        provider: str,
        external_contact_id: str,
    ) -> CrmContactRecord | None:
        for record in self.records:
            if (
                record.tenant_id == tenant_id
                and record.provider == provider
                and record.external_contact_id == external_contact_id
            ):
                return record
        return None

    async def add(self, record: CrmContactRecord) -> None:
        self.records.append(record)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None


def snapshot(**overrides: object) -> ContactSourceSnapshot:
    values: dict[str, object] = {
        "contact_id": CONTACT,
        "display_name": "Synthetic Ada Example",
        "email": "ada@example.invalid",
        "phone": "+15550001001",
        "company": "Analytical Engines (synthetic)",
        "source": "website",
        "custom_fields": {"tier": "gold"},
    }
    values.update(overrides)
    return ContactSourceSnapshot(**values)  # type: ignore[arg-type]


def build_service(
    *,
    adapter: MockCrmAdapter | None = None,
    failures: Mapping[CrmOperation, CrmAdapterError] | None = None,
) -> tuple[
    ContactUpsertService,
    FakeOperationRepository,
    InMemoryContactSourceRepository,
    InMemoryCrmContactRecordRepository,
    MockCrmAdapter,
]:
    sources = InMemoryContactSourceRepository()
    records = InMemoryCrmContactRecordRepository()
    operations = FakeOperationRepository()
    ledger = OperationLedgerService(operations, clock=lambda: NOW)
    mock_adapter = adapter or MockCrmAdapter(failures=failures or {})
    service = ContactUpsertService(
        contacts=sources,
        records=records,
        adapter=mock_adapter,
        ledger=ledger,
        provider="mock-crm",
        clock=lambda: NOW,
    )
    return service, operations, sources, records, mock_adapter


async def test_successful_upsert_writes_mapping_custom_fields_and_confirmation() -> None:
    service, operations, sources, records, adapter = build_service()
    sources.add(TENANT, snapshot())

    result = await service.sync(TENANT, CONTACT)

    assert result.state is ContactSyncState.CONFIRMED
    assert result.action is UpsertAction.CREATED
    assert result.external_contact_id == "mock-contact-0001"
    assert result.mapping_version == DEFAULT_CONTACT_MAPPING.version

    assert len(records.records) == 1
    mapping = records.records[0]
    assert mapping.tenant_id == TENANT
    assert mapping.contact_id == CONTACT
    assert mapping.external_contact_id == "mock-contact-0001"
    assert mapping.mapping_version == DEFAULT_CONTACT_MAPPING.version

    assert len(operations.operations) == 1
    operation = operations.operations[0]
    assert operation.state is ExternalOperationState.CONFIRMED
    assert operation.provider == "mock-crm"
    assert operation.operation_type == "contact_upsert"
    assert [attempt.state for attempt in operations.attempts] == [
        ExternalOperationState.PREPARED,
        ExternalOperationState.SUBMITTED,
        ExternalOperationState.CONFIRMED,
    ]

    stored = adapter._contacts["mock-contact-0001"]
    assert stored.source == "website"
    assert stored.custom_fields == (CustomFieldValue("custom_tier", "gold"),)


async def test_repeated_sync_is_idempotent_and_does_not_duplicate_records() -> None:
    service, operations, sources, records, adapter = build_service()
    sources.add(TENANT, snapshot())

    first = await service.sync(TENANT, CONTACT)
    second = await service.sync(TENANT, CONTACT)

    assert first.state is ContactSyncState.CONFIRMED
    assert second.state is ContactSyncState.REPLAYED
    assert second.external_contact_id == first.external_contact_id
    assert second.action is UpsertAction.UNCHANGED
    assert len(adapter._contacts) == 1
    assert len(records.records) == 1
    assert len(operations.operations) == 1


async def test_changed_fields_update_the_same_external_record() -> None:
    service, operations, sources, records, adapter = build_service()
    sources.add(TENANT, snapshot())

    first = await service.sync(TENANT, CONTACT)
    sources.add(TENANT, snapshot(display_name="Synthetic Ada Lovelace"))
    second = await service.sync(TENANT, CONTACT)

    assert first.external_contact_id == second.external_contact_id
    assert second.state is ContactSyncState.CONFIRMED
    assert second.action is UpsertAction.UPDATED
    assert len(adapter._contacts) == 1
    assert len(records.records) == 1
    assert len(operations.operations) == 2


async def test_timeout_marks_outcome_unknown_and_blocks_blind_retry() -> None:
    service, operations, sources, records, _adapter = build_service(
        failures={
            CrmOperation.UPSERT_CONTACT: CrmOutcomeUnknownError("synthetic timeout after send")
        }
    )
    sources.add(TENANT, snapshot())

    result = await service.sync(TENANT, CONTACT)

    assert result.state is ContactSyncState.OUTCOME_UNKNOWN
    assert result.external_contact_id is None
    assert records.records == []
    assert len(operations.operations) == 1
    assert operations.operations[0].state is ExternalOperationState.OUTCOME_UNKNOWN
    assert [attempt.state for attempt in operations.attempts] == [
        ExternalOperationState.PREPARED,
        ExternalOperationState.SUBMITTED,
        ExternalOperationState.OUTCOME_UNKNOWN,
    ]

    with pytest.raises(ContactUpsertInFlightError):
        await service.sync(TENANT, CONTACT)
    assert len(operations.attempts) == 3


async def test_contact_from_another_tenant_is_not_visible() -> None:
    service, _operations, sources, _records, _adapter = build_service()
    sources.add(OTHER_TENANT, snapshot())

    with pytest.raises(ContactSourceNotFoundError):
        await service.sync(TENANT, CONTACT)


def test_mapping_declares_all_required_targets_and_rejects_unknown_custom_fields() -> None:
    targets = {item.target_field for item in DEFAULT_CONTACT_MAPPING.fields}
    assert {"full_name", "email", "phone", "source"} <= targets

    mapped = DEFAULT_CONTACT_MAPPING.map(
        ContactSource(
            display_name="Synthetic Example",
            email="example@example.invalid",
            phone="+15550009999",
            source="website",
            custom_fields={"tier": "gold"},
        )
    )
    assert mapped.custom_fields == (CustomFieldValue("custom_tier", "gold"),)

    with pytest.raises(ContactMappingError):
        DEFAULT_CONTACT_MAPPING.map(
            ContactSource(
                display_name="Synthetic Example",
                source="website",
                custom_fields={"undeclared": "value"},
            )
        )
