"""Provider-neutral CRM port (CF-030, ADR-106).

Domain and application code depends on :class:`CrmAdapterPort` only. Provider
adapters own SDKs, credentials, retry quirks and payload translation. Nothing
in this module imports a vendor package or the mock adapter.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from backend.integrations.contracts.dto import (
    AccountContext,
    CanonicalContact,
    ConnectionTestResult,
    ContactMatchCriteria,
    ContactSearchResult,
    ContactUpsertMapping,
    ContactUpsertResult,
    NormalizedWebhookEvent,
    OwnerAssignmentResult,
    OwnerMapping,
    PipelineMapping,
    PipelineUpdateResult,
)


@runtime_checkable
class CrmAdapterPort(Protocol):
    """Replaceable CRM adapter boundary (ADR-007, ADR-106)."""

    @property
    def adapter_name(self) -> str:
        """Stable logical adapter name for diagnostics; never a payload field."""
        ...

    async def test_connection(self) -> ConnectionTestResult:
        """Verify that stored credentials and scopes still work."""
        ...

    async def get_account_context(self) -> AccountContext:
        """Describe the connected account and its current capabilities."""
        ...

    async def search_contact(self, criteria: ContactMatchCriteria) -> ContactSearchResult:
        """Look up an external contact without creating or merging anything."""
        ...

    async def upsert_contact(
        self,
        contact: CanonicalContact,
        mapping: ContactUpsertMapping | None = None,
    ) -> ContactUpsertResult:
        """Create or update one external contact.

        An ambiguous match raises :class:`CrmAmbiguousMatchError` instead of
        choosing a record. An unconfirmed write raises
        :class:`CrmOutcomeUnknownError`; callers must reconcile before retrying.
        """
        ...

    async def assign_owner(
        self,
        external_contact_id: str,
        owner_mapping: OwnerMapping,
    ) -> OwnerAssignmentResult:
        """Assign an external contact to a mapped owner."""
        ...

    async def update_pipeline(
        self,
        external_record_id: str,
        pipeline_mapping: PipelineMapping,
    ) -> PipelineUpdateResult:
        """Place an external record in a mapped pipeline stage."""
        ...

    async def normalize_webhook(
        self,
        provider_payload: Mapping[str, object],
    ) -> NormalizedWebhookEvent:
        """Translate a provider webhook body into the canonical event shape.

        Malformed payloads raise :class:`CrmMappingError`; unsupported event
        types raise :class:`CrmPermanentError`. The returned event never
        contains the original body or provider-specific keys.
        """
        ...
