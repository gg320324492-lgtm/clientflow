"""Database tests for suppression history and unsubscribe tokens (CF-061).

These exercise the real PostgreSQL guards: append-only history, survival of a
contact and lead deletion, single-use token semantics and tenant isolation.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationChannel,
    CommunicationSuppression,
    CommunicationUnsubscribeToken,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.policy import ReasonCode, SendPermissionDecision
from backend.communication.suppression import SuppressionGate
from backend.communication.suppression_service import (
    UnsubscribeTokenAlreadyUsedError,
    UnsubscribeTokenExpiredError,
    UnsubscribeTokenInvalidError,
    append_suppression,
    consume_unsubscribe_token,
    hash_unsubscribe_token,
    is_suppressed,
    issue_unsubscribe_token,
)
from backend.communication.tests.conftest import TenantFixture
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import Lead

pytestmark = pytest.mark.integration

RECIPIENT = "Suppressed.Person@Example.test"
NORMALIZED = "suppressed.person@example.test"
CHANNEL = CommunicationChannel.EMAIL
EARLY = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LATE = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
POLICY_VERSION = "2026.12.1"


async def _append(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    captured_at: datetime = LATE,
    reason: SuppressionReason = SuppressionReason.UNSUBSCRIBED,
    evidence_ref: str = "provider-event:1",
    recipient: str = RECIPIENT,
) -> CommunicationSuppression:
    record = await append_suppression(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=recipient,
        channel=CHANNEL,
        reason=reason,
        source=EvidenceSource.USER,
        captured_at=captured_at,
        evidence_ref=evidence_ref,
        policy_version=POLICY_VERSION,
    )
    await session.commit()
    return record


async def test_no_record_is_not_suppressed(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants

    decision = await is_suppressed(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        now=LATE,
    )

    assert decision.suppressed is False


async def test_latest_suppression_wins_and_history_is_kept(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _append(
        session,
        tenant,
        captured_at=EARLY,
        reason=SuppressionReason.MANUAL,
        evidence_ref="manual:1",
    )
    latest = await _append(
        session,
        tenant,
        captured_at=LATE,
        reason=SuppressionReason.COMPLAINED,
        evidence_ref="provider:2",
    )

    decision = await is_suppressed(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier="  SUPPRESSED.person@example.TEST  ",
        channel=CHANNEL,
        now=LATE,
    )
    total = await session.scalar(select(func.count()).select_from(CommunicationSuppression))

    assert decision.suppressed is True
    assert decision.reason is SuppressionReason.COMPLAINED
    assert decision.suppression_id == latest.id
    assert total == 2


async def test_future_suppression_is_hidden_from_a_back_dated_check(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _append(session, tenant, captured_at=LATE)

    decision = await is_suppressed(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        now=EARLY,
    )

    assert decision.suppressed is False


async def test_suppression_survives_lead_and_contact_deletion(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    contact = Contact(tenant_id=tenant.tenant_id, display_name="Suppressed Person")
    session.add(contact)
    await session.flush()
    session.add(
        ContactIdentifier(
            tenant_id=tenant.tenant_id,
            contact_id=contact.id,
            identifier_type=ContactIdentifierType.EMAIL,
            normalized_value=NORMALIZED,
        )
    )
    session.add(Lead(tenant_id=tenant.tenant_id, contact_id=contact.id, source="webform"))
    await session.commit()

    await _append(session, tenant)

    # Deleting the contact cascades to the lead; the suppression row has no
    # foreign key into either table and must remain effective.
    await session.execute(delete(Contact).where(Contact.id == contact.id))
    await session.commit()

    leads = await session.scalar(select(func.count()).select_from(Lead))
    identifiers = await session.scalar(select(func.count()).select_from(ContactIdentifier))
    history = await session.scalar(select(func.count()).select_from(CommunicationSuppression))
    decision = await is_suppressed(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        now=LATE,
    )

    assert leads == 0
    assert identifiers == 0
    assert history == 1
    assert decision.suppressed is True
    assert decision.reason is SuppressionReason.UNSUBSCRIBED


@pytest.mark.parametrize("operation", ["update", "delete"])
async def test_suppression_history_cannot_be_rewritten(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
    operation: str,
) -> None:
    tenant, _ = tenants
    await _append(session, tenant)

    statement: Any
    if operation == "update":
        statement = (
            update(CommunicationSuppression)
            .where(CommunicationSuppression.tenant_id == tenant.tenant_id)
            .values(reason=SuppressionReason.MANUAL.value)
        )
    else:
        statement = delete(CommunicationSuppression).where(
            CommunicationSuppression.tenant_id == tenant.tenant_id
        )

    with pytest.raises(IntegrityError):
        await session.execute(statement)
    await session.rollback()


async def test_od29_erased_rewrite_is_the_only_allowed_update(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    record = await _append(session, tenant)
    await session.flush()

    # The one permitted transition: plaintext -> salted hash with erased_at.
    await session.execute(
        update(CommunicationSuppression)
        .where(CommunicationSuppression.id == record.id)
        .values(
            recipient_identifier="hmac-sha256:" + "a" * 64,
            evidence_ref="purge-erased:synthetic",
            erased_at=LATE,
        )
    )
    await session.flush()
    await session.refresh(record)
    assert record.erased_at == LATE
    assert record.recipient_identifier.startswith("hmac-sha256:")

    # Once erased, the row is immutable again: a second update that would
    # change the evidence pointer is still rejected by the trigger.
    with pytest.raises(IntegrityError):
        await session.execute(
            update(CommunicationSuppression)
            .where(CommunicationSuppression.id == record.id)
            .values(evidence_ref="second-rewrite")
        )
    await session.rollback()


async def test_hash_without_erased_at_is_still_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    record = await _append(session, tenant)
    await session.flush()

    with pytest.raises(IntegrityError):
        await session.execute(
            update(CommunicationSuppression)
            .where(CommunicationSuppression.id == record.id)
            .values(recipient_identifier="hmac-sha256:" + "b" * 64)
        )
    await session.rollback()


async def test_issue_stores_only_the_hash(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants

    issued = await issue_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        issued_at=EARLY,
        expires_at=LATE,
    )
    await session.commit()
    stored = await session.scalar(
        select(CommunicationUnsubscribeToken).where(
            CommunicationUnsubscribeToken.id == issued.token_id
        )
    )
    token_hash = hash_unsubscribe_token(issued.token)

    assert stored is not None
    assert stored.token_hash == token_hash
    assert stored.token_hash != issued.token


async def test_consume_marks_the_token_and_rejects_replay(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    issued = await issue_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        issued_at=EARLY,
        expires_at=LATE,
    )
    await session.commit()

    consumed = await consume_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        token=issued.token,
        channel=CHANNEL,
        now=EARLY + timedelta(hours=1),
    )
    await session.commit()

    assert consumed.token_id == issued.token_id
    assert consumed.recipient_identifier == NORMALIZED
    assert consumed.consumed_at == EARLY + timedelta(hours=1)

    with pytest.raises(UnsubscribeTokenAlreadyUsedError):
        await consume_unsubscribe_token(
            session,
            tenant_id=tenant.tenant_id,
            token=issued.token,
            channel=CHANNEL,
            now=EARLY + timedelta(hours=2),
        )


async def test_forged_token_is_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants

    with pytest.raises(UnsubscribeTokenInvalidError):
        await consume_unsubscribe_token(
            session,
            tenant_id=tenant.tenant_id,
            token=f"forged-{uuid4().hex}",
            channel=CHANNEL,
            now=EARLY,
        )


async def test_token_cannot_cross_tenants(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    owner, other = tenants
    issued = await issue_unsubscribe_token(
        session,
        tenant_id=owner.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        issued_at=EARLY,
        expires_at=LATE,
    )
    await session.commit()

    with pytest.raises(UnsubscribeTokenInvalidError):
        await consume_unsubscribe_token(
            session,
            tenant_id=other.tenant_id,
            token=issued.token,
            channel=CHANNEL,
            now=EARLY + timedelta(hours=1),
        )


async def test_expired_token_is_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    issued = await issue_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        issued_at=EARLY,
        expires_at=EARLY + timedelta(hours=1),
    )
    await session.commit()

    with pytest.raises(UnsubscribeTokenExpiredError):
        await consume_unsubscribe_token(
            session,
            tenant_id=tenant.tenant_id,
            token=issued.token,
            channel=CHANNEL,
            now=LATE,
        )


async def test_suppression_gate_and_policy_gate_are_independent(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _append(session, tenant)
    suppressed = await is_suppressed(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        now=LATE,
    )
    policy_allowed = SendPermissionDecision(
        allowed=True,
        reasons=(),
        policy_version=POLICY_VERSION,
        matched_rule_id="de-email-marketing",
    )
    policy_blocked = SendPermissionDecision(
        allowed=False,
        reasons=(ReasonCode.EVIDENCE_MISSING,),
        policy_version=POLICY_VERSION,
        matched_rule_id=None,
    )
    clear = await is_suppressed(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier="clear@example.test",
        channel=CHANNEL,
        now=LATE,
    )

    assert (
        SuppressionGate(suppression=suppressed, policy_allowed=policy_allowed.allowed).allowed
        is False
    )
    assert (
        SuppressionGate(suppression=clear, policy_allowed=policy_blocked.allowed).allowed is False
    )
    assert SuppressionGate(suppression=clear, policy_allowed=policy_allowed.allowed).allowed is True


async def test_issue_rejects_a_lifetime_beyond_the_cap(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]

    with pytest.raises(ValueError, match="maximum unsubscribe token lifetime"):
        await issue_unsubscribe_token(
            session,
            tenant_id=tenant.tenant_id,
            recipient_identifier=RECIPIENT,
            channel=CHANNEL,
            issued_at=EARLY,
            expires_at=EARLY + timedelta(days=31),
        )


async def test_issue_honours_a_stricter_caller_cap(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant = tenants[0]

    with pytest.raises(ValueError, match="maximum unsubscribe token lifetime"):
        await issue_unsubscribe_token(
            session,
            tenant_id=tenant.tenant_id,
            recipient_identifier=RECIPIENT,
            channel=CHANNEL,
            issued_at=EARLY,
            expires_at=EARLY + timedelta(days=2),
            max_ttl=timedelta(days=1),
        )
