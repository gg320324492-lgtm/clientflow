"""GoHighLevel PIT adapter: read-first, write-deferred (CF-032).

The adapter implements :class:`CrmAdapterPort` for a stored PIT credential.
Only connection test, account context and contact search are wired. Every write
operation and webhook normalization raises a provider-neutral
``CrmPermanentError`` so no caller can mistake the deferred surface for a live
one:

* contact writes stay in M3b and require the M4 operation ledger,
* webhooks are blocked under PIT and deferred by ``DECISION-20261206-05``.

The provider-shaped payload never escapes this module: the transport protocol
returns mappings, and :meth:`HighLevelPitAdapter.search_contact` converts them
into canonical DTOs. The adapter never logs or embeds the token.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from backend.integrations.contracts.dto import (
    AccountContext,
    CanonicalContact,
    ConnectionTestResult,
    ContactMatchCriteria,
    ContactMatchStatus,
    ContactRecord,
    ContactSearchResult,
    ContactUpsertMapping,
    ContactUpsertResult,
    CrmCapability,
    NormalizedWebhookEvent,
    OwnerAssignmentResult,
    OwnerMapping,
    PipelineMapping,
    PipelineUpdateResult,
)
from backend.integrations.contracts.errors import (
    CrmAdapterError,
    CrmMappingError,
    CrmPermanentError,
)
from backend.integrations.contracts.operations import CrmOperation

WEBHOOK_DEFERRAL_REASON = (
    "GoHighLevel webhook normalization is unsupported on the PIT path "
    "(DECISION-20261206-05); webhook subscriptions require a Marketplace/OAuth app."
)
WRITE_DEFERRAL_REASON = (
    "GoHighLevel contact writes are deferred to M3b and require the M4 operation ledger."
)


class HighLevelReadClient(Protocol):
    """Live read transport. No implementation is enabled by CF-032."""

    async def test_connection(self, *, token: str, location_id: str) -> ConnectionTestResult:
        """Verify the token and location against the vendor API."""
        ...

    async def get_location(self, *, token: str, location_id: str) -> Mapping[str, object]:
        """Return the provider's location record for account context."""
        ...

    async def search_contacts(
        self,
        *,
        token: str,
        location_id: str,
        criteria: ContactMatchCriteria,
    ) -> Sequence[Mapping[str, object]]:
        """Return provider contact records matching ``criteria``."""
        ...


class DisabledHighLevelReadClient:
    """Default transport: refuses every live call.

    CF-032 is storage and synthetic test only. Live verification requires a
    separate, explicitly authorized step; until then a caller must inject a
    different client to exercise read behavior.
    """

    async def test_connection(self, *, token: str, location_id: str) -> ConnectionTestResult:
        del token, location_id
        raise CrmPermanentError(
            "Live GoHighLevel calls are disabled in CF-032; use the synthetic connection test.",
            operation=CrmOperation.TEST_CONNECTION,
        )

    async def get_location(self, *, token: str, location_id: str) -> Mapping[str, object]:
        del token, location_id
        raise CrmPermanentError(
            "Live GoHighLevel calls are disabled in CF-032.",
            operation=CrmOperation.GET_ACCOUNT_CONTEXT,
        )

    async def search_contacts(
        self,
        *,
        token: str,
        location_id: str,
        criteria: ContactMatchCriteria,
    ) -> Sequence[Mapping[str, object]]:
        del token, location_id, criteria
        raise CrmPermanentError(
            "Live GoHighLevel calls are disabled in CF-032.",
            operation=CrmOperation.SEARCH_CONTACT,
        )


def _text(value: object) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _contact_from_provider(item: Mapping[str, object]) -> ContactRecord:
    external_id = _text(item.get("id"))
    if external_id is None:
        raise CrmMappingError(
            "A provider contact record is missing its stable id.",
            operation=CrmOperation.SEARCH_CONTACT,
        )
    first_name = _text(item.get("firstName"))
    last_name = _text(item.get("lastName"))
    combined = " ".join(part for part in (first_name, last_name) if part) or None
    full_name = _text(item.get("fullName")) or _text(item.get("contactName")) or combined
    if full_name is None:
        raise CrmMappingError(
            "A provider contact record is missing a display name.",
            operation=CrmOperation.SEARCH_CONTACT,
        )
    return ContactRecord(
        external_id=external_id,
        full_name=full_name,
        email=_text(item.get("email")),
        phone=_text(item.get("phone")),
        company=_text(item.get("companyName")) or _text(item.get("company")),
        owner_external_id=_text(item.get("assignedTo")),
    )


@dataclass(frozen=True, slots=True)
class _AdapterIdentity:
    location_id: str
    display_name: str
    scopes: tuple[str, ...]


class HighLevelPitAdapter:
    """Read-first ``CrmAdapterPort`` implementation for a PIT connection."""

    def __init__(
        self,
        *,
        token: str,
        location_id: str,
        scopes: Sequence[str] = (),
        display_name: str = "",
        client: HighLevelReadClient | None = None,
    ) -> None:
        if not token:
            raise CrmAdapterError("A connection token is required.")
        if not location_id:
            raise CrmAdapterError("A location id is required.")
        self._token = token
        self._identity = _AdapterIdentity(
            location_id=location_id,
            display_name=display_name.strip(),
            scopes=tuple(scopes),
        )
        self._client: HighLevelReadClient = client or DisabledHighLevelReadClient()

    @property
    def adapter_name(self) -> str:
        return "highlevel-pit"

    @property
    def location_id(self) -> str:
        return self._identity.location_id

    @property
    def scopes(self) -> tuple[str, ...]:
        return self._identity.scopes

    async def test_connection(self) -> ConnectionTestResult:
        return await self._client.test_connection(
            token=self._token,
            location_id=self._identity.location_id,
        )

    async def get_account_context(self) -> AccountContext:
        payload = await self._client.get_location(
            token=self._token,
            location_id=self._identity.location_id,
        )
        display_name = (
            self._identity.display_name or _text(payload.get("name")) or self._identity.location_id
        )
        timezone = _text(payload.get("timezone"))
        return AccountContext(
            external_account_id=self._identity.location_id,
            display_name=display_name,
            timezone=timezone,
            # Read-only surface: no write or webhook capability is advertised
            # even when the token's vendor scopes would allow more.
            capabilities=frozenset({CrmCapability.CONTACT_SEARCH}),
        )

    async def search_contact(self, criteria: ContactMatchCriteria) -> ContactSearchResult:
        payloads = await self._client.search_contacts(
            token=self._token,
            location_id=self._identity.location_id,
            criteria=criteria,
        )
        matches: list[ContactRecord] = []
        seen: set[str] = set()
        for payload in payloads:
            record = _contact_from_provider(payload)
            if record.external_id in seen:
                continue
            seen.add(record.external_id)
            matches.append(record)
        if not matches:
            return ContactSearchResult(status=ContactMatchStatus.NOT_FOUND)
        if len(matches) == 1:
            return ContactSearchResult(
                status=ContactMatchStatus.FOUND,
                matches=(matches[0],),
            )
        return ContactSearchResult(
            status=ContactMatchStatus.AMBIGUOUS,
            matches=tuple(matches),
        )

    async def upsert_contact(
        self,
        contact: CanonicalContact,
        mapping: ContactUpsertMapping | None = None,
    ) -> ContactUpsertResult:
        del contact, mapping
        raise CrmPermanentError(
            WRITE_DEFERRAL_REASON,
            operation=CrmOperation.UPSERT_CONTACT,
        )

    async def assign_owner(
        self,
        external_contact_id: str,
        owner_mapping: OwnerMapping,
    ) -> OwnerAssignmentResult:
        del external_contact_id, owner_mapping
        raise CrmPermanentError(
            WRITE_DEFERRAL_REASON,
            operation=CrmOperation.ASSIGN_OWNER,
        )

    async def update_pipeline(
        self,
        external_record_id: str,
        pipeline_mapping: PipelineMapping,
    ) -> PipelineUpdateResult:
        del external_record_id, pipeline_mapping
        raise CrmPermanentError(
            WRITE_DEFERRAL_REASON,
            operation=CrmOperation.UPDATE_PIPELINE,
        )

    async def normalize_webhook(
        self,
        provider_payload: Mapping[str, object],
    ) -> NormalizedWebhookEvent:
        del provider_payload
        raise CrmPermanentError(
            WEBHOOK_DEFERRAL_REASON,
            operation=CrmOperation.NORMALIZE_WEBHOOK,
        )
