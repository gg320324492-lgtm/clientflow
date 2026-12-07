"""Idempotent provider webhook ingestion (CF-108).

One delivery produces at most one webhook event row and, for bounce /
complaint / unsubscribe events, one append-only suppression row. Both rows are
written and committed in the caller's transaction before the route answers.

Duplicate semantics, implemented against database uniqueness rather than an
in-memory cache so they hold across processes:

* an existing row with the same ``(tenant, provider, fingerprint)`` returns
  ``duplicate`` and writes nothing;
* an existing row with the same provider event id but a different fingerprint
  raises :class:`WebhookConflictError` (``409``);
* a concurrent insert that loses the unique race is classified the same way
  after the transaction is rolled back.

The payload never decides which tenant the event belongs to: the tenant comes
from the injected :class:`ProviderWebhookConfigResolver`. The only business
state it may cause is the mapped suppression reason.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationChannel,
    CommunicationWebhookEvent,
    EvidenceSource,
)
from backend.communication.suppression_service import append_suppression
from backend.communication.webhooks.errors import (
    WebhookConflictError,
    WebhookStorageError,
)
from backend.communication.webhooks.events import (
    WebhookEventEnvelope,
    idempotency_fingerprint,
    parse_event,
    payload_digest,
    suppression_reason_for,
)
from backend.communication.webhooks.signature import (
    DEFAULT_TIMESTAMP_TOLERANCE,
    ProviderWebhookConfig,
    ProviderWebhookConfigResolver,
    resolve_provider_config,
    verify_webhook_signature,
)

WEBHOOK_POLICY_PROVENANCE = "webhook:provider-event"
"""Suppression rows created here record this provenance tag.

The suppression decision never reads it. A provider-delivered unsubscribe must
not depend on a tenant policy row being present at the moment it arrives.
"""


class WebhookIngestOutcome(StrEnum):
    """Outcome of one successful (non-error) delivery."""

    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"


@dataclass(frozen=True, slots=True)
class WebhookIngestResult:
    """Result returned to the route. The route does not expose ``event_id``."""

    outcome: WebhookIngestOutcome
    event_id: UUID


class EmailWebhookService:
    """Authenticate, validate and persist one provider delivery."""

    def __init__(
        self,
        *,
        config_resolver: ProviderWebhookConfigResolver,
        clock: Callable[[], datetime] | None = None,
        timestamp_tolerance: timedelta = DEFAULT_TIMESTAMP_TOLERANCE,
    ) -> None:
        if timestamp_tolerance <= timedelta(0):
            raise ValueError("The timestamp tolerance must be positive.")
        self._config_resolver = config_resolver
        self._clock = clock or (lambda: datetime.now(UTC))
        self._timestamp_tolerance = timestamp_tolerance

    async def ingest(
        self,
        session: AsyncSession,
        *,
        provider: str,
        raw_body: bytes,
        headers: Mapping[str, str],
    ) -> WebhookIngestResult:
        """Verify and persist one delivery, or raise a domain error."""

        config = resolve_provider_config(self._config_resolver, provider)
        now = self._clock()
        verify_webhook_signature(
            config=config,
            headers=headers,
            raw_body=raw_body,
            now=now,
            tolerance=self._timestamp_tolerance,
        )

        envelope = parse_event(raw_body)
        fingerprint = idempotency_fingerprint(provider=config.provider, envelope=envelope)

        existing = await self._find_existing(
            session,
            config=config,
            fingerprint=fingerprint,
        )
        if existing is not None:
            return WebhookIngestResult(
                outcome=WebhookIngestOutcome.DUPLICATE,
                event_id=existing.id,
            )
        conflicting = await self._find_existing(
            session,
            config=config,
            provider_event_id=envelope.event_id,
        )
        if conflicting is not None:
            raise WebhookConflictError()

        event = CommunicationWebhookEvent(
            tenant_id=config.tenant_id,
            provider=config.provider,
            provider_event_id=envelope.event_id,
            event_type=envelope.event_type,
            delivery_state=envelope.delivery_state,
            idempotency_fingerprint=fingerprint,
            payload_digest=payload_digest(raw_body),
            received_at=now,
        )
        session.add(event)

        reason = suppression_reason_for(envelope.event_type)
        if reason is not None and envelope.recipient is not None:
            await append_suppression(
                session,
                tenant_id=config.tenant_id,
                recipient_identifier=envelope.recipient,
                channel=CommunicationChannel.EMAIL,
                reason=reason,
                source=EvidenceSource.PROVIDER,
                captured_at=now,
                evidence_ref=f"webhook:{config.provider}:{envelope.event_id}"[:200],
                policy_version=WEBHOOK_POLICY_PROVENANCE,
            )

        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            return await self._classify_race(
                session,
                config=config,
                envelope=envelope,
                fingerprint=fingerprint,
                error=exc,
            )
        except SQLAlchemyError as exc:
            await session.rollback()
            raise WebhookStorageError() from exc

        return WebhookIngestResult(
            outcome=WebhookIngestOutcome.ACCEPTED,
            event_id=event.id,
        )

    async def _classify_race(
        self,
        session: AsyncSession,
        *,
        config: ProviderWebhookConfig,
        envelope: WebhookEventEnvelope,
        fingerprint: str,
        error: IntegrityError,
    ) -> WebhookIngestResult:
        """Turn a unique-constraint race into a duplicate or a conflict."""

        duplicate = await self._find_existing(
            session,
            config=config,
            fingerprint=fingerprint,
        )
        if duplicate is not None:
            return WebhookIngestResult(
                outcome=WebhookIngestOutcome.DUPLICATE,
                event_id=duplicate.id,
            )
        conflict = await self._find_existing(
            session,
            config=config,
            provider_event_id=envelope.event_id,
        )
        if conflict is not None:
            raise WebhookConflictError() from error
        raise WebhookStorageError() from error

    async def _find_existing(
        self,
        session: AsyncSession,
        *,
        config: ProviderWebhookConfig,
        fingerprint: str | None = None,
        provider_event_id: str | None = None,
    ) -> CommunicationWebhookEvent | None:
        statement = select(CommunicationWebhookEvent).where(
            CommunicationWebhookEvent.tenant_id == config.tenant_id,
            CommunicationWebhookEvent.provider == config.provider,
        )
        if fingerprint is not None:
            statement = statement.where(
                CommunicationWebhookEvent.idempotency_fingerprint == fingerprint
            )
        if provider_event_id is not None:
            statement = statement.where(
                CommunicationWebhookEvent.provider_event_id == provider_event_id
            )
        return await session.scalar(statement)
