"""Read-only inbound delivery records for webhook endpoints (CF-154).

Every accepted inbound delivery is stored as one immutable ``lead_source_event``
row. This module is the read side of that record: the operations console needs to
answer "did the supplier's delivery arrive, was it deduplicated, and which lead
did it become" without exposing any payload material.

Invariants:

* every query is scoped by the server-derived ``tenant_id`` **and** the
  endpoint id, so a foreign endpoint behaves exactly like a missing one;
* the projection only ever exposes the eight operational fields listed in
  :class:`WebhookDeliveryItem` — ``payload_metadata``,
  ``encrypted_payload_ref`` and ``idempotency_key`` are never returned;
* the module never writes: ingestion stays in
  :mod:`backend.leads.intake.outbox_repository` and the inline projection.

The response shape (``items`` / ``total`` / ``limit`` / ``offset``) matches the
review queue so the console can reuse one pagination convention.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.models import WebhookEndpoint

DEFAULT_DELIVERY_LIMIT = 25
MAX_DELIVERY_LIMIT = 100
MAX_DELIVERY_OFFSET = 1_000_000


class WebhookDeliveryError(Exception):
    """A delivery query the operations console cannot satisfy."""

    status_code: int = 400
    code: str = "webhook_delivery_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidDeliveryQueryError(WebhookDeliveryError):
    """Pagination or filter parameters are out of range."""

    status_code = 422
    code = "invalid_delivery_query"


class DeliveryEndpointNotFoundError(WebhookDeliveryError):
    """The endpoint does not exist inside the caller's tenant."""

    status_code = 404
    code = "endpoint_not_found"

    def __init__(self) -> None:
        super().__init__("The webhook endpoint was not found.")


@dataclass(frozen=True, slots=True)
class WebhookDeliveryItem:
    """One inbound delivery as the operations console sees it."""

    id: UUID
    source: str
    source_event_id: str | None
    identity_mode: str | None
    processing_state: SourceEventProcessingState
    payload_hash: str
    lead_id: UUID | None
    received_at: object

    @classmethod
    def from_row(cls, row: LeadSourceEvent) -> WebhookDeliveryItem:
        """Project one stored row onto the operational read model."""
        return cls(
            id=row.id,
            source=row.source,
            source_event_id=row.source_event_id,
            identity_mode=row.identity_mode,
            processing_state=row.processing_state,
            payload_hash=row.payload_hash,
            lead_id=row.lead_id,
            received_at=row.received_at,
        )


@dataclass(frozen=True, slots=True)
class WebhookDeliveryPage:
    """One page of delivery records plus the filtered total."""

    items: Sequence[WebhookDeliveryItem]
    total: int
    limit: int
    offset: int


class WebhookDeliveryRepository(Protocol):
    """Persistence reads used by :class:`WebhookDeliveryService`."""

    async def endpoint_exists(self, tenant_id: UUID, endpoint_id: UUID) -> bool:
        """Whether the tenant owns an endpoint with that id."""

    async def fetch_page(
        self,
        tenant_id: UUID,
        endpoint_id: UUID,
        *,
        processing_state: SourceEventProcessingState | None,
        lead_id: UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[Sequence[WebhookDeliveryItem], int]:
        """Return one page of deliveries and the filtered total."""


class SqlWebhookDeliveryRepository:
    """SQLAlchemy-backed delivery reads."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def endpoint_exists(self, tenant_id: UUID, endpoint_id: UUID) -> bool:
        # Existence is a property of the endpoint row, not of its deliveries:
        # a freshly created endpoint with no traffic must still return an empty
        # page instead of 404. Revoked endpoints keep their history visible.
        statement = select(WebhookEndpoint.id).where(
            WebhookEndpoint.tenant_id == tenant_id,
            WebhookEndpoint.id == endpoint_id,
        )
        return (await self._session.execute(statement.limit(1))).first() is not None

    async def fetch_page(
        self,
        tenant_id: UUID,
        endpoint_id: UUID,
        *,
        processing_state: SourceEventProcessingState | None,
        lead_id: UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[Sequence[WebhookDeliveryItem], int]:
        conditions = [
            LeadSourceEvent.tenant_id == tenant_id,
            LeadSourceEvent.endpoint_id == endpoint_id,
        ]
        if processing_state is not None:
            conditions.append(LeadSourceEvent.processing_state == processing_state)
        if lead_id is not None:
            conditions.append(LeadSourceEvent.lead_id == lead_id)

        total = int(
            (
                await self._session.execute(
                    select(func.count()).select_from(LeadSourceEvent).where(*conditions)
                )
            ).scalar_one()
        )

        rows = (
            (
                await self._session.execute(
                    select(LeadSourceEvent)
                    .where(*conditions)
                    .order_by(LeadSourceEvent.received_at.desc(), LeadSourceEvent.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )

        return tuple(WebhookDeliveryItem.from_row(row) for row in rows), total


class WebhookDeliveryService:
    """Validate query parameters and read one tenant-scoped delivery page."""

    def __init__(self, repository: WebhookDeliveryRepository) -> None:
        self._repository = repository

    async def list_deliveries(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        processing_state: SourceEventProcessingState | None,
        lead_id: UUID | None,
        limit: int,
        offset: int,
    ) -> WebhookDeliveryPage:
        if not 1 <= limit <= MAX_DELIVERY_LIMIT:
            raise InvalidDeliveryQueryError(f"limit 必须在 1 到 {MAX_DELIVERY_LIMIT} 之间。")
        if not 0 <= offset <= MAX_DELIVERY_OFFSET:
            raise InvalidDeliveryQueryError(f"offset 必须在 0 到 {MAX_DELIVERY_OFFSET} 之间。")
        if not await self._repository.endpoint_exists(tenant_id, endpoint_id):
            raise DeliveryEndpointNotFoundError()

        items, total = await self._repository.fetch_page(
            tenant_id,
            endpoint_id,
            processing_state=processing_state,
            lead_id=lead_id,
            limit=limit,
            offset=offset,
        )
        return WebhookDeliveryPage(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )
