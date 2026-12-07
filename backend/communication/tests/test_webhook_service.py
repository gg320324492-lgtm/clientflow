"""Database tests for idempotent provider webhook ingestion (CF-108).

The schema fixture is the real PostgreSQL schema. Signatures use a fake secret
and the clock is injected; no provider is contacted.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationSuppression,
    CommunicationWebhookEvent,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.tests.conftest import TenantFixture
from backend.communication.webhooks import (
    EmailWebhookService,
    InvalidSignatureError,
    ProviderWebhookConfig,
    StaleSignatureError,
    StaticWebhookConfigResolver,
    WebhookConflictError,
    WebhookIngestOutcome,
    WebhookPayloadError,
    WebhookUnauthorizedError,
    sign_webhook_request,
)
from backend.communication.webhooks.signature import SIGNATURE_HEADER, TIMESTAMP_HEADER

pytestmark = pytest.mark.integration

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TIMESTAMP = str(int(NOW.timestamp()))
SECRET = "synthetic-webhook-secret-service-0001"
RECIPIENT = "Person@Example.test"
NORMALIZED = "person@example.test"


def _service(tenant: TenantFixture | None = None) -> EmailWebhookService:
    tenant_id = tenant.tenant_id if tenant is not None else TENANT_ID
    return EmailWebhookService(
        config_resolver=StaticWebhookConfigResolver(
            {
                "sparkpost": ProviderWebhookConfig(
                    provider="sparkpost",
                    tenant_id=tenant_id,
                    secret=SECRET,
                )
            }
        ),
        clock=lambda: NOW,
    )


def _body(
    *,
    event_id: str = "evt-0001",
    event_type: str = "unsubscribe",
    recipient: str | None = RECIPIENT,
    delivery_state: str | None = None,
) -> bytes:
    payload: dict[str, object] = {"event_id": event_id, "event_type": event_type}
    if recipient is not None:
        payload["recipient"] = recipient
    if delivery_state is not None:
        payload["delivery_state"] = delivery_state
    return json.dumps(payload).encode()


def _headers(body: bytes, *, secret: str = SECRET, timestamp: str = TIMESTAMP) -> dict[str, str]:
    return {
        TIMESTAMP_HEADER: timestamp,
        SIGNATURE_HEADER: sign_webhook_request(secret=secret, timestamp=timestamp, raw_body=body),
    }


async def _count(session: AsyncSession, model: type[object]) -> int:
    value = await session.scalar(select(func.count()).select_from(model))
    assert value is not None
    return int(value)


async def test_bounce_appends_event_and_hard_bounce_suppression(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = _body(event_type="bounce")

    result = await _service(tenant).ingest(
        session,
        provider="sparkpost",
        raw_body=body,
        headers=_headers(body),
    )

    assert result.outcome is WebhookIngestOutcome.ACCEPTED
    event = await session.scalar(select(CommunicationWebhookEvent))
    assert event is not None
    assert event.tenant_id == tenant.tenant_id
    assert event.provider == "sparkpost"
    assert event.provider_event_id == "evt-0001"

    suppression = await session.scalar(select(CommunicationSuppression))
    assert suppression is not None
    assert suppression.recipient_identifier == NORMALIZED
    assert suppression.reason is SuppressionReason.HARD_BOUNCED
    assert suppression.source is EvidenceSource.PROVIDER


async def test_complaint_and_unsubscribe_map_to_their_reasons(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    service = _service(tenant)

    for event_id, event_type, reason in (
        ("evt-complaint", "complaint", SuppressionReason.COMPLAINED),
        ("evt-unsubscribe", "unsubscribe", SuppressionReason.UNSUBSCRIBED),
    ):
        body = _body(event_id=event_id, event_type=event_type)
        await service.ingest(session, provider="sparkpost", raw_body=body, headers=_headers(body))

        rows = (
            await session.scalars(
                select(CommunicationSuppression).where(CommunicationSuppression.reason == reason)
            )
        ).all()
        assert len(rows) == 1


async def test_duplicate_delivery_returns_duplicate_without_processing_twice(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    service = _service(tenant)
    body = _body()
    headers = _headers(body)

    first = await service.ingest(session, provider="sparkpost", raw_body=body, headers=headers)
    second = await service.ingest(session, provider="sparkpost", raw_body=body, headers=headers)

    assert first.outcome is WebhookIngestOutcome.ACCEPTED
    assert second.outcome is WebhookIngestOutcome.DUPLICATE
    assert second.event_id == first.event_id
    assert await _count(session, CommunicationWebhookEvent) == 1
    assert await _count(session, CommunicationSuppression) == 1


async def test_new_event_id_with_same_content_is_a_duplicate(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    service = _service(tenant)
    first_body = _body(event_id="evt-0001")
    second_body = _body(event_id="evt-0002")

    await service.ingest(
        session,
        provider="sparkpost",
        raw_body=first_body,
        headers=_headers(first_body),
    )
    result = await service.ingest(
        session,
        provider="sparkpost",
        raw_body=second_body,
        headers=_headers(second_body),
    )

    assert result.outcome is WebhookIngestOutcome.DUPLICATE
    assert await _count(session, CommunicationWebhookEvent) == 1
    assert await _count(session, CommunicationSuppression) == 1


async def test_same_event_id_with_different_content_is_a_conflict(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    service = _service(tenant)
    first_body = _body(event_id="evt-0001", recipient=RECIPIENT)
    changed_body = _body(event_id="evt-0001", recipient="other@example.test")

    await service.ingest(
        session,
        provider="sparkpost",
        raw_body=first_body,
        headers=_headers(first_body),
    )
    with pytest.raises(WebhookConflictError):
        await service.ingest(
            session,
            provider="sparkpost",
            raw_body=changed_body,
            headers=_headers(changed_body),
        )

    assert await _count(session, CommunicationWebhookEvent) == 1
    assert await _count(session, CommunicationSuppression) == 1


async def test_delivery_event_writes_no_suppression(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = _body(event_type="delivery", recipient=None, delivery_state="delivered")

    result = await _service(tenant).ingest(
        session,
        provider="sparkpost",
        raw_body=body,
        headers=_headers(body),
    )

    assert result.outcome is WebhookIngestOutcome.ACCEPTED
    assert await _count(session, CommunicationWebhookEvent) == 1
    assert await _count(session, CommunicationSuppression) == 0


async def test_invalid_signature_writes_nothing(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = _body()

    with pytest.raises(InvalidSignatureError):
        await _service(tenant).ingest(
            session,
            provider="sparkpost",
            raw_body=body + b" ",
            headers=_headers(body),
        )

    assert await _count(session, CommunicationWebhookEvent) == 0
    assert await _count(session, CommunicationSuppression) == 0


async def test_stale_signature_writes_nothing(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = _body()
    stale = str(int(NOW.timestamp()) - 3600)

    with pytest.raises(StaleSignatureError):
        await _service(tenant).ingest(
            session,
            provider="sparkpost",
            raw_body=body,
            headers=_headers(body, timestamp=stale),
        )

    assert await _count(session, CommunicationWebhookEvent) == 0


async def test_invalid_payload_writes_nothing(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = b'{"event_id": "evt-0001", "event_type": "opened"}'

    with pytest.raises(WebhookPayloadError):
        await _service(tenant).ingest(
            session,
            provider="sparkpost",
            raw_body=body,
            headers=_headers(body),
        )

    assert await _count(session, CommunicationWebhookEvent) == 0


async def test_unknown_provider_is_unauthorized(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = _body()

    with pytest.raises(WebhookUnauthorizedError):
        await _service(tenant).ingest(
            session,
            provider="mailgun",
            raw_body=body,
            headers=_headers(body),
        )
