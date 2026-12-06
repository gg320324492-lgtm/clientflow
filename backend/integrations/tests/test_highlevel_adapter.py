"""Read-first GoHighLevel adapter contract (CF-032).

The transport is faked; no network call, credential or customer data is used.
The suite proves the adapter satisfies the CF-030 port, advertises only the
approved read capability, and fails closed on every deferred write or webhook.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

import pytest

from backend.integrations.contracts.dto import (
    CanonicalContact,
    ConnectionStatus,
    ConnectionTestResult,
    ContactMatchCriteria,
    ContactMatchStatus,
    CrmCapability,
    OwnerMapping,
    PipelineMapping,
)
from backend.integrations.contracts.errors import (
    CrmAdapterError,
    CrmMappingError,
    CrmPermanentError,
)
from backend.integrations.contracts.operations import CrmOperation
from backend.integrations.contracts.ports import CrmAdapterPort
from backend.integrations.highlevel.adapter import (
    DisabledHighLevelReadClient,
    HighLevelPitAdapter,
)

TOKEN = "pit-synthetic-token-0001"
LOCATION = "loc_synthetic_1"


class FakeReadClient:
    def __init__(
        self,
        *,
        location: Mapping[str, object] | None = None,
        contacts: Sequence[Mapping[str, object]] = (),
        test_status: ConnectionStatus = ConnectionStatus.CONNECTED,
    ) -> None:
        self.location = location or {"name": "Synthetic Location", "timezone": "UTC"}
        self.contacts = contacts
        self.test_status = test_status
        self.calls: list[str] = []
        self.tokens: list[str] = []

    async def test_connection(self, *, token: str, location_id: str) -> ConnectionTestResult:
        self.calls.append("test_connection")
        self.tokens.append(token)
        assert location_id == LOCATION
        return ConnectionTestResult(
            status=self.test_status,
            checked_at=datetime(2026, 12, 6, 12, 0, tzinfo=UTC),
            latency_ms=5,
        )

    async def get_location(self, *, token: str, location_id: str) -> Mapping[str, object]:
        self.calls.append("get_location")
        self.tokens.append(token)
        assert location_id == LOCATION
        return self.location

    async def search_contacts(
        self,
        *,
        token: str,
        location_id: str,
        criteria: ContactMatchCriteria,
    ) -> Sequence[Mapping[str, object]]:
        self.calls.append("search_contacts")
        self.tokens.append(token)
        assert location_id == LOCATION
        assert criteria.email is not None
        return self.contacts


def _adapter(
    client: FakeReadClient | None = None,
    *,
    display_name: str = "Synthetic",
) -> HighLevelPitAdapter:
    return HighLevelPitAdapter(
        token=TOKEN,
        location_id=LOCATION,
        scopes=("contacts.readonly",),
        display_name=display_name,
        client=client,
    )


def _criteria() -> ContactMatchCriteria:
    return ContactMatchCriteria(email="synthetic@example.test")


async def test_adapter_satisfies_the_provider_neutral_port() -> None:
    adapter = _adapter(FakeReadClient())
    assert isinstance(adapter, CrmAdapterPort)
    assert adapter.adapter_name == "highlevel-pit"
    assert adapter.location_id == LOCATION
    assert adapter.scopes == ("contacts.readonly",)
    assert TOKEN not in repr(adapter)


async def test_account_context_advertises_only_contact_search() -> None:
    client = FakeReadClient()
    adapter = _adapter(client)

    context = await adapter.get_account_context()

    assert context.external_account_id == LOCATION
    assert context.display_name == "Synthetic"
    assert context.timezone == "UTC"
    assert context.capabilities == frozenset({CrmCapability.CONTACT_SEARCH})
    assert not context.supports(CrmCapability.CONTACT_UPSERT)
    assert not context.supports(CrmCapability.WEBHOOK_NORMALIZATION)
    assert client.tokens == [TOKEN]


async def test_account_context_falls_back_to_location_name_when_display_name_empty() -> None:
    adapter = _adapter(FakeReadClient(location={"name": "Fallback Location"}), display_name="")
    context = await adapter.get_account_context()
    assert context.display_name == "Fallback Location"
    assert context.timezone is None


async def test_search_contact_returns_found_and_confirms_token_reaches_transport_only() -> None:
    client = FakeReadClient(
        contacts=[
            {
                "id": "contact_1",
                "firstName": "Synthetic",
                "lastName": "Person",
                "email": "synthetic@example.test",
                "phone": "+10000000000",
                "companyName": "Synthetic Co",
                "assignedTo": "owner_1",
                "unexpectedVendorField": "must not escape",
            }
        ]
    )
    adapter = _adapter(client)

    result = await adapter.search_contact(_criteria())

    assert result.status is ContactMatchStatus.FOUND
    assert len(result.matches) == 1
    record = result.matches[0]
    assert record.external_id == "contact_1"
    assert record.full_name == "Synthetic Person"
    assert record.company == "Synthetic Co"
    assert record.owner_external_id == "owner_1"
    assert not hasattr(record, "unexpectedVendorField")
    assert client.tokens == [TOKEN]


async def test_search_contact_reports_not_found_and_ambiguity_without_dedup_leak() -> None:
    empty = _adapter(FakeReadClient(contacts=[]))
    assert (await empty.search_contact(_criteria())).status is ContactMatchStatus.NOT_FOUND

    ambiguous = _adapter(
        FakeReadClient(
            contacts=[
                {"id": "contact_1", "fullName": "One"},
                {"id": "contact_2", "fullName": "Two"},
                {"id": "contact_1", "fullName": "One duplicate"},
            ]
        )
    )
    result = await ambiguous.search_contact(_criteria())
    assert result.status is ContactMatchStatus.AMBIGUOUS
    assert [match.external_id for match in result.matches] == ["contact_1", "contact_2"]


async def test_display_name_and_id_fallbacks_still_require_a_name() -> None:
    with_name = _adapter(FakeReadClient(contacts=[{"id": "c1", "contactName": "Fallback"}]))
    found = await with_name.search_contact(_criteria())
    assert found.matches[0].full_name == "Fallback"

    missing_id = _adapter(FakeReadClient(contacts=[{"fullName": "No Id"}]))
    with pytest.raises(CrmMappingError) as missing_id_exc:
        await missing_id.search_contact(_criteria())
    assert missing_id_exc.value.category.value == "mapping_invalid"

    missing_name = _adapter(FakeReadClient(contacts=[{"id": "c2"}]))
    with pytest.raises(CrmMappingError):
        await missing_name.search_contact(_criteria())


async def test_deferred_writes_and_webhooks_fail_closed() -> None:
    adapter = _adapter(FakeReadClient())

    with pytest.raises(CrmPermanentError) as upsert:
        await adapter.upsert_contact(CanonicalContact(full_name="Synthetic Person"))
    assert upsert.value.operation is CrmOperation.UPSERT_CONTACT
    assert upsert.value.retryable is False

    with pytest.raises(CrmPermanentError) as owner:
        await adapter.assign_owner(
            "contact_1",
            OwnerMapping(owner_key="owner", external_owner_id="owner_1"),
        )
    assert owner.value.operation is CrmOperation.ASSIGN_OWNER

    with pytest.raises(CrmPermanentError) as pipeline:
        await adapter.update_pipeline(
            "contact_1",
            PipelineMapping(
                stage_key="stage",
                external_pipeline_id="pipeline_1",
                external_stage_id="stage_1",
            ),
        )
    assert pipeline.value.operation is CrmOperation.UPDATE_PIPELINE

    with pytest.raises(CrmPermanentError) as webhook:
        await adapter.normalize_webhook({"type": "ContactCreate", "id": "event_1"})
    assert webhook.value.operation is CrmOperation.NORMALIZE_WEBHOOK
    assert "DECISION-20261206-05" in str(webhook.value)
    assert "unsupported" in str(webhook.value)


async def test_default_transport_refuses_every_live_call() -> None:
    adapter = _adapter(client=None)
    assert isinstance(adapter._client, DisabledHighLevelReadClient)  # noqa: SLF001

    with pytest.raises(CrmPermanentError) as test_exc:
        await adapter.test_connection()
    assert test_exc.value.operation is CrmOperation.TEST_CONNECTION

    with pytest.raises(CrmPermanentError):
        await adapter.get_account_context()
    with pytest.raises(CrmPermanentError):
        await adapter.search_contact(_criteria())


def test_constructor_rejects_missing_credential_or_location() -> None:
    with pytest.raises(CrmAdapterError):
        HighLevelPitAdapter(token="", location_id=LOCATION)
    with pytest.raises(CrmAdapterError):
        HighLevelPitAdapter(token=TOKEN, location_id="")


async def test_deferred_errors_never_include_credential_material() -> None:
    adapter = _adapter(FakeReadClient())
    with pytest.raises(CrmPermanentError) as exc_info:
        await adapter.normalize_webhook({})
    assert TOKEN not in str(exc_info.value)
    assert TOKEN not in repr(exc_info.value.as_details())
