"""In-memory CRM adapter for contract tests (CF-030).

This adapter is deliberately small and synthetic. It implements the same
:class:`~backend.integrations.contracts.ports.CrmAdapterPort` as a real
provider adapter and is the only place in the test suite allowed to know a
"provider" payload shape. No network access, credentials or real customer data
is involved.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import cast

from backend.integrations.contracts.dto import (
    AccountContext,
    CanonicalContact,
    ConnectionStatus,
    ConnectionTestResult,
    ContactMatchCriteria,
    ContactMatchStatus,
    ContactRecord,
    ContactSearchResult,
    ContactUpsertMapping,
    ContactUpsertResult,
    CrmCapability,
    CrmWebhookEventType,
    NormalizedWebhookEvent,
    OwnerAssignmentResult,
    OwnerMapping,
    PipelineMapping,
    PipelineUpdateResult,
    UpsertAction,
)
from backend.integrations.contracts.errors import (
    CrmAdapterError,
    CrmAmbiguousMatchError,
    CrmMappingError,
    CrmNotFoundError,
    CrmPermanentError,
)
from backend.integrations.contracts.operations import CrmOperation

SYNTHETIC_ACCOUNT_ID = "mock-account-001"

SYNTHETIC_CONTACTS: tuple[ContactRecord, ...] = (
    ContactRecord(
        external_id="mock-contact-1001",
        full_name="Synthetic Ada Example",
        email="ada@example.invalid",
        phone="+15550001001",
        company="Analytical Engines (synthetic)",
        owner_external_id="mock-owner-1",
        pipeline_external_id="mock-pipeline-1",
        pipeline_stage_external_id="mock-stage-new",
    ),
    ContactRecord(
        external_id="mock-contact-1002",
        full_name="Synthetic Grace Example",
        email="grace@example.invalid",
        phone="+15550001002",
        company="Compilers (synthetic)",
        owner_external_id="mock-owner-2",
        pipeline_external_id="mock-pipeline-1",
        pipeline_stage_external_id="mock-stage-contacted",
    ),
)

# Only this module knows the synthetic provider's wire vocabulary. A real
# adapter would have its own table in its own package.
_MOCK_EVENT_TYPES: dict[str, CrmWebhookEventType] = {
    "ContactCreate": CrmWebhookEventType.CONTACT_CREATED,
    "ContactUpdate": CrmWebhookEventType.CONTACT_UPDATED,
    "ContactDelete": CrmWebhookEventType.CONTACT_DELETED,
    "OpportunityStageChange": CrmWebhookEventType.PIPELINE_CHANGED,
}


def _as_mapping(value: object, field_name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise CrmMappingError(
            f"{field_name} must be an object",
            operation=CrmOperation.NORMALIZE_WEBHOOK,
        )
    return cast(Mapping[str, object], value)


def _required_str(
    payload: Mapping[str, object],
    key: str,
    *,
    operation: CrmOperation,
) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CrmMappingError(f"{key} must be a non-empty string", operation=operation)
    return value


def _optional_str(
    payload: Mapping[str, object],
    key: str,
    *,
    operation: CrmOperation,
) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise CrmMappingError(f"{key} must be a non-empty string", operation=operation)
    return value


def _parse_changed_fields(data: Mapping[str, object]) -> tuple[str, ...]:
    value = data.get("changedFields")
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise CrmMappingError(
            "changedFields must be a list of strings",
            operation=CrmOperation.NORMALIZE_WEBHOOK,
        )
    fields = tuple(value)
    if any(not isinstance(field, str) or not field.strip() for field in fields):
        raise CrmMappingError(
            "changedFields must be a list of strings",
            operation=CrmOperation.NORMALIZE_WEBHOOK,
        )
    return cast(tuple[str, ...], fields)


def _normalize_email(value: str | None) -> str | None:
    return value.strip().casefold() if value is not None else None


def _normalize_phone(value: str | None) -> str | None:
    if value is None:
        return None
    digits = "".join(character for character in value if character.isdigit())
    return digits or None


class MockCrmAdapter:
    """In-memory implementation of :class:`CrmAdapterPort` for contract tests."""

    def __init__(
        self,
        *,
        contacts: Iterable[ContactRecord] = (),
        account: AccountContext | None = None,
        connection_status: ConnectionStatus = ConnectionStatus.CONNECTED,
        latency_ms: int | None = 0,
        failures: Mapping[CrmOperation, CrmAdapterError] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        seeded = tuple(contacts)
        self._contacts: dict[str, ContactRecord] = {
            contact.external_id: contact for contact in seeded
        }
        if len(self._contacts) != len(seeded):
            raise ValueError("seeded contacts must have unique external ids")
        self._account = account or AccountContext(
            external_account_id=SYNTHETIC_ACCOUNT_ID,
            display_name="Synthetic CRM Account",
            timezone="UTC",
            capabilities=frozenset(CrmCapability),
        )
        self._connection_status = connection_status
        self._latency_ms = latency_ms
        self._failures = dict(failures or {})
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sequence = 0

    @property
    def adapter_name(self) -> str:
        """Stable logical adapter name for diagnostics."""
        return "mock-crm"

    def _maybe_fail(self, operation: CrmOperation) -> None:
        error = self._failures.get(operation)
        if error is not None:
            raise error

    def _matching_records(self, criteria: ContactMatchCriteria) -> list[ContactRecord]:
        if criteria.external_id is not None:
            record = self._contacts.get(criteria.external_id)
            return [] if record is None else [record]

        email = _normalize_email(criteria.email)
        phone = _normalize_phone(criteria.phone)
        matches: list[ContactRecord] = []
        for record in sorted(self._contacts.values(), key=lambda item: item.external_id):
            if email is not None and _normalize_email(record.email) != email:
                continue
            if phone is not None and _normalize_phone(record.phone) != phone:
                continue
            matches.append(record)
        return matches

    async def test_connection(self) -> ConnectionTestResult:
        self._maybe_fail(CrmOperation.TEST_CONNECTION)
        return ConnectionTestResult(
            status=self._connection_status,
            checked_at=self._clock(),
            latency_ms=self._latency_ms,
        )

    async def get_account_context(self) -> AccountContext:
        self._maybe_fail(CrmOperation.GET_ACCOUNT_CONTEXT)
        return self._account

    async def search_contact(self, criteria: ContactMatchCriteria) -> ContactSearchResult:
        self._maybe_fail(CrmOperation.SEARCH_CONTACT)
        matches = self._matching_records(criteria)
        if not matches:
            return ContactSearchResult(status=ContactMatchStatus.NOT_FOUND)
        if len(matches) == 1:
            return ContactSearchResult(status=ContactMatchStatus.FOUND, matches=(matches[0],))
        return ContactSearchResult(
            status=ContactMatchStatus.AMBIGUOUS,
            matches=tuple(matches),
        )

    def _next_external_id(self) -> str:
        while True:
            self._sequence += 1
            external_id = f"mock-contact-{self._sequence:04d}"
            if external_id not in self._contacts:
                return external_id

    @staticmethod
    def _apply_mapping(
        record: ContactRecord,
        mapping: ContactUpsertMapping | None,
    ) -> ContactRecord:
        if mapping is None:
            return record
        updated = record
        if mapping.owner is not None:
            updated = replace(updated, owner_external_id=mapping.owner.external_owner_id)
        if mapping.pipeline is not None:
            updated = replace(
                updated,
                pipeline_external_id=mapping.pipeline.external_pipeline_id,
                pipeline_stage_external_id=mapping.pipeline.external_stage_id,
            )
        return updated

    async def upsert_contact(
        self,
        contact: CanonicalContact,
        mapping: ContactUpsertMapping | None = None,
    ) -> ContactUpsertResult:
        self._maybe_fail(CrmOperation.UPSERT_CONTACT)

        existing: ContactRecord | None = None
        if contact.external_id is not None:
            existing = self._contacts.get(contact.external_id)
        elif contact.email is not None or contact.phone is not None:
            criteria = ContactMatchCriteria(email=contact.email, phone=contact.phone)
            matches = self._matching_records(criteria)
            if len(matches) > 1:
                raise CrmAmbiguousMatchError(
                    "several external contacts matched; review before upserting",
                    operation=CrmOperation.UPSERT_CONTACT,
                )
            if matches:
                existing = matches[0]

        if existing is None:
            record = ContactRecord(
                external_id=contact.external_id or self._next_external_id(),
                full_name=contact.full_name,
                email=contact.email,
                phone=contact.phone,
                company=contact.company,
                source=contact.source,
                custom_fields=contact.custom_fields,
            )
            record = self._apply_mapping(record, mapping)
            self._contacts[record.external_id] = record
            return ContactUpsertResult(action=UpsertAction.CREATED, contact=record)

        updated = replace(
            existing,
            full_name=contact.full_name,
            email=contact.email if contact.email is not None else existing.email,
            phone=contact.phone if contact.phone is not None else existing.phone,
            company=contact.company if contact.company is not None else existing.company,
            source=contact.source if contact.source is not None else existing.source,
            custom_fields=(
                contact.custom_fields if contact.custom_fields else existing.custom_fields
            ),
        )
        updated = self._apply_mapping(updated, mapping)
        self._contacts[updated.external_id] = updated
        action = UpsertAction.UNCHANGED if updated == existing else UpsertAction.UPDATED
        return ContactUpsertResult(action=action, contact=updated)

    def _require_contact(self, external_contact_id: str) -> ContactRecord:
        record = self._contacts.get(external_contact_id)
        if record is None:
            raise CrmNotFoundError(
                "external contact was not found",
                operation=CrmOperation.ASSIGN_OWNER,
            )
        return record

    async def assign_owner(
        self,
        external_contact_id: str,
        owner_mapping: OwnerMapping,
    ) -> OwnerAssignmentResult:
        self._maybe_fail(CrmOperation.ASSIGN_OWNER)
        record = self._require_contact(external_contact_id)
        updated = replace(record, owner_external_id=owner_mapping.external_owner_id)
        self._contacts[updated.external_id] = updated
        return OwnerAssignmentResult(contact=updated, mapping=owner_mapping)

    async def update_pipeline(
        self,
        external_record_id: str,
        pipeline_mapping: PipelineMapping,
    ) -> PipelineUpdateResult:
        self._maybe_fail(CrmOperation.UPDATE_PIPELINE)
        record = self._contacts.get(external_record_id)
        if record is None:
            raise CrmNotFoundError(
                "external record was not found",
                operation=CrmOperation.UPDATE_PIPELINE,
            )
        updated = replace(
            record,
            pipeline_external_id=pipeline_mapping.external_pipeline_id,
            pipeline_stage_external_id=pipeline_mapping.external_stage_id,
        )
        self._contacts[updated.external_id] = updated
        return PipelineUpdateResult(
            record_external_id=external_record_id,
            contact=updated,
            mapping=pipeline_mapping,
        )

    async def normalize_webhook(
        self,
        provider_payload: Mapping[str, object],
    ) -> NormalizedWebhookEvent:
        self._maybe_fail(CrmOperation.NORMALIZE_WEBHOOK)

        operation = CrmOperation.NORMALIZE_WEBHOOK
        event_key = _required_str(provider_payload, "type", operation=operation)
        event_type = _MOCK_EVENT_TYPES.get(event_key)
        if event_type is None:
            raise CrmPermanentError(
                "unsupported webhook event type",
                operation=operation,
            )

        event_id = _required_str(provider_payload, "eventId", operation=operation)
        occurred_raw = _required_str(provider_payload, "occurredAt", operation=operation)
        try:
            occurred_at = datetime.fromisoformat(occurred_raw)
        except ValueError as exc:
            raise CrmMappingError(
                "occurredAt is not a valid ISO-8601 timestamp",
                operation=operation,
            ) from exc
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            raise CrmMappingError(
                "occurredAt must include a timezone",
                operation=operation,
            )

        account_id = (
            _optional_str(provider_payload, "locationId", operation=operation)
            or self._account.external_account_id
        )
        data = _as_mapping(provider_payload.get("data", {}), "data")
        external_contact_id = _required_str(data, "id", operation=operation)
        changed_fields = _parse_changed_fields(data)

        if event_type is CrmWebhookEventType.PIPELINE_CHANGED:
            return NormalizedWebhookEvent(
                event_id=event_id,
                event_type=event_type,
                occurred_at=occurred_at,
                external_account_id=account_id,
                external_contact_id=external_contact_id,
                changed_fields=changed_fields,
                pipeline_external_id=_required_str(data, "pipelineId", operation=operation),
                pipeline_stage_external_id=_required_str(data, "stageId", operation=operation),
            )

        if event_type is CrmWebhookEventType.CONTACT_DELETED:
            return NormalizedWebhookEvent(
                event_id=event_id,
                event_type=event_type,
                occurred_at=occurred_at,
                external_account_id=account_id,
                external_contact_id=external_contact_id,
                changed_fields=changed_fields,
            )

        contact = CanonicalContact(
            full_name=_required_str(data, "name", operation=operation),
            email=_optional_str(data, "email", operation=operation),
            phone=_optional_str(data, "phone", operation=operation),
            company=_optional_str(data, "company", operation=operation),
            external_id=external_contact_id,
        )
        return NormalizedWebhookEvent(
            event_id=event_id,
            event_type=event_type,
            occurred_at=occurred_at,
            external_account_id=account_id,
            external_contact_id=external_contact_id,
            contact=contact,
            changed_fields=changed_fields,
        )
