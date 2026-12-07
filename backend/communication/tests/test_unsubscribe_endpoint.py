"""Tokenized unsubscribe service and end-to-end send gate behaviour (CF-108).

The real schema fixture is used. A token is issued through CF-061, consumed
through this card's service, and the CF-064 ``SendGate`` is then asked whether
a later marketing send may proceed. No provider is contacted.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.delivery import SendGate, SendGateRequest
from backend.communication.models import (
    CommunicationChannel,
    CommunicationSuppression,
    EvidenceSource,
    MessagePurpose,
    SuppressionReason,
)
from backend.communication.policy import ReasonCode, RecipientContext
from backend.communication.suppression_service import (
    issue_unsubscribe_token,
)
from backend.communication.tests.conftest import TenantFixture
from backend.communication.unsubscribe import (
    UnsubscribeOutcome,
    consume_unsubscribe_link,
)
from backend.communication.webhooks import (
    EmailWebhookService,
    ProviderWebhookConfig,
    StaticWebhookConfigResolver,
    sign_webhook_request,
)
from backend.communication.webhooks.signature import SIGNATURE_HEADER, TIMESTAMP_HEADER

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TIMESTAMP = str(int(NOW.timestamp()))
SECRET = "synthetic-webhook-secret-unsubscribe-0001"
RECIPIENT = "Unsubscribe.Me@Example.test"
NORMALIZED = "unsubscribe.me@example.test"
OPERATION_KEY = "email:cf-108:e2e:1"


async def _issue(session: AsyncSession, tenant: TenantFixture) -> str:
    issued = await issue_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CommunicationChannel.EMAIL,
        issued_at=NOW,
        expires_at=NOW + timedelta(days=7),
    )
    await session.commit()
    return issued.token


def _gate_request(tenant: TenantFixture) -> SendGateRequest:
    return SendGateRequest(
        tenant_id=tenant.tenant_id,
        operation_key=OPERATION_KEY,
        recipient_identifier=RECIPIENT,
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        recipient=RecipientContext(jurisdiction="DE"),
        now=NOW,
        workflow_run_id=None,
        workflow_step_run_id=None,
    )


async def _assert_blocked(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    reason: SuppressionReason,
) -> None:
    decision = await SendGate().evaluate(session, _gate_request(tenant))

    assert decision.allowed is False
    assert ReasonCode.RECIPIENT_SUPPRESSED in {blocker.reason for blocker in decision.blockers}
    assert decision.snapshot.suppression_reason is reason


async def test_token_consumption_appends_unsubscribed_suppression(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    token = await _issue(session, tenant)

    result = await consume_unsubscribe_link(session, token=token, now=NOW)

    assert result.outcome is UnsubscribeOutcome.UNSUBSCRIBED
    assert "token" not in asdict(result)
    assert "recipient" not in asdict(result)
    assert token not in repr(result)

    suppression = await session.scalar(select(CommunicationSuppression))
    assert suppression is not None
    assert suppression.recipient_identifier == NORMALIZED
    assert suppression.reason is SuppressionReason.UNSUBSCRIBED
    assert suppression.source is EvidenceSource.USER


async def test_second_use_is_explicitly_already_used(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    token = await _issue(session, tenant)

    first = await consume_unsubscribe_link(session, token=token, now=NOW)
    second = await consume_unsubscribe_link(session, token=token, now=NOW)

    assert first.outcome is UnsubscribeOutcome.UNSUBSCRIBED
    assert second.outcome is UnsubscribeOutcome.ALREADY_USED
    count = await session.scalar(select(func.count()).select_from(CommunicationSuppression))
    assert count == 1


async def test_unknown_token_is_invalid_and_writes_nothing(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    await _issue(session, tenants[0])

    result = await consume_unsubscribe_link(session, token="not-a-real-token", now=NOW)

    assert result.outcome is UnsubscribeOutcome.INVALID
    count = await session.scalar(select(func.count()).select_from(CommunicationSuppression))
    assert count == 0


async def test_expired_token_is_invalid(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    issued = await issue_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CommunicationChannel.EMAIL,
        issued_at=NOW - timedelta(days=8),
        expires_at=NOW - timedelta(days=1),
    )
    await session.commit()

    result = await consume_unsubscribe_link(session, token=issued.token, now=NOW)

    assert result.outcome is UnsubscribeOutcome.INVALID


async def test_unsubscribe_blocks_a_later_send_gate(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    token = await _issue(session, tenant)
    await consume_unsubscribe_link(session, token=token, now=NOW)

    await _assert_blocked(session, tenant, reason=SuppressionReason.UNSUBSCRIBED)


async def test_complaint_webhook_blocks_a_later_send_gate(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = json.dumps(
        {
            "event_id": "evt-complaint-e2e",
            "event_type": "complaint",
            "recipient": RECIPIENT,
        }
    ).encode()
    service = EmailWebhookService(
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

    await service.ingest(
        session,
        provider="sparkpost",
        raw_body=body,
        headers={
            TIMESTAMP_HEADER: TIMESTAMP,
            SIGNATURE_HEADER: sign_webhook_request(
                secret=SECRET,
                timestamp=TIMESTAMP,
                raw_body=body,
            ),
        },
    )

    await _assert_blocked(session, tenant, reason=SuppressionReason.COMPLAINED)


async def test_hard_bounce_webhook_blocks_a_later_send_gate(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]
    body = json.dumps(
        {
            "event_id": "evt-bounce-e2e",
            "event_type": "bounce",
            "recipient": RECIPIENT,
        }
    ).encode()
    service = EmailWebhookService(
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

    await service.ingest(
        session,
        provider="sparkpost",
        raw_body=body,
        headers={
            TIMESTAMP_HEADER: TIMESTAMP,
            SIGNATURE_HEADER: sign_webhook_request(
                secret=SECRET,
                timestamp=TIMESTAMP,
                raw_body=body,
            ),
        },
    )

    await _assert_blocked(session, tenant, reason=SuppressionReason.HARD_BOUNCED)


async def test_suppression_from_one_tenant_does_not_block_another(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    first, second = tenants
    token = await _issue(session, first)
    await consume_unsubscribe_link(session, token=token, now=NOW)

    decision = await SendGate().evaluate(session, _gate_request(second))

    assert ReasonCode.RECIPIENT_SUPPRESSED not in {blocker.reason for blocker in decision.blockers}
    assert decision.snapshot.suppression_reason is None
