"""Deterministic webhook fault injection (CF-125).

Two behaviours are pinned here:

* **Arrival order is not a semantic.** The ingress treats every delivery as an
  independent idempotent event keyed by ``(provider event id, content
  fingerprint)``. A provider event that logically happened earlier may arrive
  after one that happened later; both are accepted. If the product ever needs
  ordering guarantees, that is a new decision — this file records what the
  system does today, not a wish.
* **The signature timestamp window is closed at exactly ``tolerance``.** The
  verifier uses ``abs(now - timestamp) <= tolerance``. The existing suite only
  probes 299 s and 301 s, which cannot tell ``<=`` from ``<``; the 300 s points
  are asserted here on both sides.

The ordering tests use the real PostgreSQL schema. The boundary tests are pure
unit checks against the signed request helper.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationSuppression,
    CommunicationWebhookEvent,
    SuppressionReason,
)
from backend.communication.tests.conftest import TenantFixture
from backend.communication.webhooks import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    EmailWebhookService,
    ProviderWebhookConfig,
    StaleSignatureError,
    StaticWebhookConfigResolver,
    WebhookIngestOutcome,
    sign_webhook_request,
)
from backend.shared.security.webhooks import timestamp_is_fresh

pytestmark = [pytest.mark.integration, pytest.mark.reliability]

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SECRET = "synthetic-webhook-secret-fault-0001"
RECIPIENT = "Person@Example.test"
NORMALIZED = "person@example.test"


def _service(tenant: TenantFixture) -> EmailWebhookService:
    return EmailWebhookService(
        config_resolver=StaticWebhookConfigResolver(
            {
                "sparkpost": ProviderWebhookConfig(
                    provider="sparkpost",
                    tenant_id=tenant.tenant_id,
                    secret=SECRET,
                )
            }
        ),
        clock=lambda: NOW,
    )


def _body(
    *,
    event_id: str,
    event_type: str,
    recipient: str | None = None,
    delivery_state: str | None = None,
    occurred_at: str | None = None,
) -> bytes:
    payload: dict[str, object] = {"event_id": event_id, "event_type": event_type}
    if recipient is not None:
        payload["recipient"] = recipient
    if delivery_state is not None:
        payload["delivery_state"] = delivery_state
    if occurred_at is not None:
        payload["occurred_at"] = occurred_at
    return json.dumps(payload).encode()


def _headers(body: bytes, *, timestamp: str) -> dict[str, str]:
    return {
        TIMESTAMP_HEADER: timestamp,
        SIGNATURE_HEADER: sign_webhook_request(
            secret=SECRET,
            timestamp=timestamp,
            raw_body=body,
        ),
    }


async def _count(session: AsyncSession, model: type[object]) -> int:
    value = await session.scalar(select(func.count()).select_from(model))
    assert value is not None
    return int(value)


async def test_out_of_order_deliveries_are_independent_events(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """A later occurrence arriving first must not block or reorder the earlier one."""

    tenant = tenants[0]
    service = _service(tenant)
    timestamp = str(int(NOW.timestamp()))

    # The bounce happened at 12:05 but is delivered first.
    bounce = _body(
        event_id="evt-provider-late",
        event_type="bounce",
        recipient=RECIPIENT,
        occurred_at="2026-12-07T12:05:00Z",
    )
    first = await service.ingest(
        session,
        provider="sparkpost",
        raw_body=bounce,
        headers=_headers(bounce, timestamp=timestamp),
    )

    # The delivered event happened at 12:00 but arrives afterwards.
    delivery = _body(
        event_id="evt-provider-early",
        event_type="delivery",
        delivery_state="delivered",
        occurred_at="2026-12-07T12:00:00Z",
    )
    second = await service.ingest(
        session,
        provider="sparkpost",
        raw_body=delivery,
        headers=_headers(delivery, timestamp=timestamp),
    )

    assert first.outcome is WebhookIngestOutcome.ACCEPTED
    assert second.outcome is WebhookIngestOutcome.ACCEPTED
    assert first.event_id != second.event_id
    assert await _count(session, CommunicationWebhookEvent) == 2
    assert await _count(session, CommunicationSuppression) == 1

    suppression = await session.scalar(select(CommunicationSuppression))
    assert suppression is not None
    assert suppression.recipient_identifier == NORMALIZED
    assert suppression.reason is SuppressionReason.HARD_BOUNCED

    # Replaying the earlier-occurring delivery dedupes on its own fingerprint;
    # the late-arriving bounce does not make it a conflict.
    replay = await service.ingest(
        session,
        provider="sparkpost",
        raw_body=delivery,
        headers=_headers(delivery, timestamp=timestamp),
    )
    assert replay.outcome is WebhookIngestOutcome.DUPLICATE
    assert await _count(session, CommunicationWebhookEvent) == 2
    assert await _count(session, CommunicationSuppression) == 1


@pytest.mark.parametrize("offset_seconds", [-300, 300])
async def test_timestamp_at_exact_tolerance_is_accepted(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
    offset_seconds: int,
) -> None:
    """Exactly ``tolerance`` away is inside the closed window."""

    tenant = tenants[0]
    body = _body(event_id=f"evt-boundary-{offset_seconds}", event_type="delivery")
    timestamp = str(int(NOW.timestamp()) + offset_seconds)

    result = await _service(tenant).ingest(
        session,
        provider="sparkpost",
        raw_body=body,
        headers=_headers(body, timestamp=timestamp),
    )

    assert result.outcome is WebhookIngestOutcome.ACCEPTED
    assert await _count(session, CommunicationWebhookEvent) == 1


@pytest.mark.parametrize("offset_seconds", [-301, 301])
async def test_timestamp_past_tolerance_is_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
    offset_seconds: int,
) -> None:
    """One second beyond the closed window is stale on both sides."""

    tenant = tenants[0]
    body = _body(event_id=f"evt-stale-{offset_seconds}", event_type="delivery")
    timestamp = str(int(NOW.timestamp()) + offset_seconds)

    with pytest.raises(StaleSignatureError):
        await _service(tenant).ingest(
            session,
            provider="sparkpost",
            raw_body=body,
            headers=_headers(body, timestamp=timestamp),
        )

    assert await _count(session, CommunicationWebhookEvent) == 0


def test_freshness_helper_includes_the_tolerance_boundary() -> None:
    """The helper itself is closed at ``tolerance``; ``<`` would fail here."""

    tolerance = timedelta(seconds=300)

    assert timestamp_is_fresh(NOW - tolerance, now=NOW, tolerance=tolerance)
    assert timestamp_is_fresh(NOW + tolerance, now=NOW, tolerance=tolerance)
    assert not timestamp_is_fresh(
        NOW - tolerance - timedelta(seconds=1), now=NOW, tolerance=tolerance
    )
    assert not timestamp_is_fresh(
        NOW + tolerance + timedelta(seconds=1), now=NOW, tolerance=tolerance
    )
