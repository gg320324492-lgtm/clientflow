"""Canonical, provider-neutral CRM data shapes (CF-030).

Domain and API code speaks only in these DTOs. A provider adapter converts its
own payloads into them at the boundary; no free-form provider dictionary is
part of the contract, so callers cannot accidentally depend on vendor fields.

``CanonicalContact`` is a write input and therefore optional-field heavy.
``ContactRecord`` is a lookup result and always carries the provider's stable
external id.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ConnectionStatus(StrEnum):
    """Outcome of a connection test."""

    CONNECTED = "connected"
    DEGRADED = "degraded"
    FAILED = "failed"


class CrmCapability(StrEnum):
    """Operations a connected account is currently able to perform."""

    CONTACT_SEARCH = "contact_search"
    CONTACT_UPSERT = "contact_upsert"
    OWNER_ASSIGNMENT = "owner_assignment"
    PIPELINE_UPDATE = "pipeline_update"
    WEBHOOK_NORMALIZATION = "webhook_normalization"


class ContactMatchStatus(StrEnum):
    """How confidently a search resolved the supplied criteria."""

    FOUND = "found"
    NOT_FOUND = "not_found"
    AMBIGUOUS = "ambiguous"


class UpsertAction(StrEnum):
    """What an upsert changed externally."""

    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


class CrmWebhookEventType(StrEnum):
    """Provider-neutral webhook event vocabulary."""

    CONTACT_CREATED = "contact.created"
    CONTACT_UPDATED = "contact.updated"
    CONTACT_DELETED = "contact.deleted"
    PIPELINE_CHANGED = "pipeline.changed"


def _require_non_empty(value: str, field_name: str) -> None:
    if not value.strip():
        raise ValueError(f"{field_name} must not be empty")


def _require_aware(value: datetime, field_name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ConnectionTestResult:
    """Result of verifying that stored credentials still work."""

    status: ConnectionStatus
    checked_at: datetime
    latency_ms: int | None = None

    def __post_init__(self) -> None:
        _require_aware(self.checked_at, "checked_at")
        if self.latency_ms is not None and self.latency_ms < 0:
            raise ValueError("latency_ms must not be negative")


@dataclass(frozen=True, slots=True)
class AccountContext:
    """The connected account as the domain needs to see it."""

    external_account_id: str
    display_name: str
    timezone: str | None = None
    capabilities: frozenset[CrmCapability] = frozenset()

    def __post_init__(self) -> None:
        _require_non_empty(self.external_account_id, "external_account_id")
        _require_non_empty(self.display_name, "display_name")

    def supports(self, capability: CrmCapability) -> bool:
        """Whether the account is currently permitted to perform an operation."""
        return capability in self.capabilities


@dataclass(frozen=True, slots=True)
class ContactMatchCriteria:
    """Inputs allowed when looking up an existing external contact.

    At least one strong identifier is required. A name alone is not enough:
    ambiguous matches must become a review task rather than a silent merge.
    """

    email: str | None = None
    phone: str | None = None
    external_id: str | None = None
    full_name: str | None = None

    def __post_init__(self) -> None:
        identifiers = (self.email, self.phone, self.external_id)
        if not any(value is not None and value.strip() for value in identifiers):
            raise ValueError("email, phone or external_id is required")
        for field_name in ("email", "phone", "external_id", "full_name"):
            value = getattr(self, field_name)
            if value is not None:
                _require_non_empty(value, field_name)


@dataclass(frozen=True, slots=True)
class CustomFieldValue:
    """One provider-neutral custom field value.

    ``name`` is the CRM-side field key produced by the explicit field mapping
    profile; it is never an arbitrary vendor payload key.
    """

    name: str
    value: str

    def __post_init__(self) -> None:
        _require_non_empty(self.name, "name")
        _require_non_empty(self.value, "value")


@dataclass(frozen=True, slots=True)
class CanonicalContact:
    """Provider-neutral contact fields accepted for an upsert.

    ``external_id`` is set only when the caller already knows the external
    record (for example after a lookup); otherwise the adapter matches first.
    ``source`` and ``custom_fields`` are carried explicitly so a write cannot
    silently lose information the mapping profile accepted.
    """

    full_name: str
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    external_id: str | None = None
    source: str | None = None
    custom_fields: tuple[CustomFieldValue, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.full_name, "full_name")
        for field_name in ("email", "phone", "company", "external_id", "source"):
            value = getattr(self, field_name)
            if value is not None:
                _require_non_empty(value, field_name)
        names = [field.name for field in self.custom_fields]
        if len(names) != len(set(names)):
            raise ValueError("custom field names must be unique")


@dataclass(frozen=True, slots=True)
class ContactRecord:
    """A contact as stored by the provider, expressed canonically."""

    external_id: str
    full_name: str
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    owner_external_id: str | None = None
    pipeline_external_id: str | None = None
    pipeline_stage_external_id: str | None = None
    source: str | None = None
    custom_fields: tuple[CustomFieldValue, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.external_id, "external_id")
        _require_non_empty(self.full_name, "full_name")
        names = [field.name for field in self.custom_fields]
        if len(names) != len(set(names)):
            raise ValueError("custom field names must be unique")


@dataclass(frozen=True, slots=True)
class ContactSearchResult:
    """Resolved search outcome with explicit ambiguity semantics."""

    status: ContactMatchStatus
    matches: tuple[ContactRecord, ...] = ()

    def __post_init__(self) -> None:
        if self.status is ContactMatchStatus.FOUND and len(self.matches) != 1:
            raise ValueError("FOUND requires exactly one match")
        if self.status is ContactMatchStatus.NOT_FOUND and self.matches:
            raise ValueError("NOT_FOUND must not carry matches")
        if self.status is ContactMatchStatus.AMBIGUOUS and len(self.matches) < 2:
            raise ValueError("AMBIGUOUS requires at least two matches")


@dataclass(frozen=True, slots=True)
class OwnerMapping:
    """Maps a ClientFlow owner key to a provider-side owner identifier."""

    owner_key: str
    external_owner_id: str

    def __post_init__(self) -> None:
        _require_non_empty(self.owner_key, "owner_key")
        _require_non_empty(self.external_owner_id, "external_owner_id")


@dataclass(frozen=True, slots=True)
class PipelineMapping:
    """Maps a canonical pipeline stage to provider-side pipeline/stage ids."""

    stage_key: str
    external_pipeline_id: str
    external_stage_id: str

    def __post_init__(self) -> None:
        _require_non_empty(self.stage_key, "stage_key")
        _require_non_empty(self.external_pipeline_id, "external_pipeline_id")
        _require_non_empty(self.external_stage_id, "external_stage_id")


@dataclass(frozen=True, slots=True)
class ContactUpsertMapping:
    """Optional mapping configuration applied during a contact upsert."""

    owner: OwnerMapping | None = None
    pipeline: PipelineMapping | None = None


@dataclass(frozen=True, slots=True)
class ContactUpsertResult:
    """Confirmed write outcome plus the canonical record afterwards."""

    action: UpsertAction
    contact: ContactRecord


@dataclass(frozen=True, slots=True)
class OwnerAssignmentResult:
    """Confirmed owner assignment."""

    contact: ContactRecord
    mapping: OwnerMapping

    def __post_init__(self) -> None:
        if self.contact.owner_external_id != self.mapping.external_owner_id:
            raise ValueError("contact owner does not match the applied mapping")


@dataclass(frozen=True, slots=True)
class PipelineUpdateResult:
    """Confirmed pipeline placement."""

    record_external_id: str
    contact: ContactRecord
    mapping: PipelineMapping

    def __post_init__(self) -> None:
        _require_non_empty(self.record_external_id, "record_external_id")
        if self.contact.external_id != self.record_external_id:
            raise ValueError("contact does not match the updated record")
        if self.contact.pipeline_stage_external_id != self.mapping.external_stage_id:
            raise ValueError("contact stage does not match the applied mapping")


@dataclass(frozen=True, slots=True)
class NormalizedWebhookEvent:
    """Provider-neutral webhook event produced inside the adapter boundary."""

    event_id: str
    event_type: CrmWebhookEventType
    occurred_at: datetime
    external_account_id: str
    external_contact_id: str | None = None
    contact: CanonicalContact | None = None
    changed_fields: tuple[str, ...] = ()
    pipeline_external_id: str | None = None
    pipeline_stage_external_id: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty(self.event_id, "event_id")
        _require_non_empty(self.external_account_id, "external_account_id")
        _require_aware(self.occurred_at, "occurred_at")
        if self.external_contact_id is not None:
            _require_non_empty(self.external_contact_id, "external_contact_id")
        if any(not field.strip() for field in self.changed_fields):
            raise ValueError("changed_fields must not contain blank names")
        if self.pipeline_external_id is not None:
            _require_non_empty(self.pipeline_external_id, "pipeline_external_id")
        if self.pipeline_stage_external_id is not None:
            _require_non_empty(self.pipeline_stage_external_id, "pipeline_stage_external_id")
        if self.event_type is CrmWebhookEventType.PIPELINE_CHANGED and (
            self.pipeline_external_id is None or self.pipeline_stage_external_id is None
        ):
            raise ValueError("PIPELINE_CHANGED requires pipeline and stage ids")
