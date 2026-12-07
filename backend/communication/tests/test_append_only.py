"""Database tests for append-only history and tenant consistency (CF-060).

The database, not application code, is the final guard: UPDATE and DELETE on
any communication history table raise, and a rule cannot reference another
tenant's policy version.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationChannel,
    CommunicationJurisdictionRule,
    CommunicationPermissionEvidence,
    CommunicationPolicyVersion,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
)
from backend.communication.policy import JurisdictionRule
from backend.communication.service import (
    PolicyVersionConflictError,
    append_permission_evidence,
    append_policy_version,
    load_active_policy_version,
    load_jurisdiction_rules,
)
from backend.communication.tests.conftest import TenantFixture

pytestmark = pytest.mark.integration

EFFECTIVE = datetime(2026, 12, 1, tzinfo=UTC)
CAPTURED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def _rule(**overrides: Any) -> JurisdictionRule:
    values: dict[str, Any] = {
        "rule_id": "de-email-marketing",
        "jurisdiction": "DE",
        "channel": CommunicationChannel.EMAIL,
        "message_purpose": MessagePurpose.MARKETING,
        "allowed": True,
        "allowed_start_local_time": time(8, 0),
        "allowed_end_local_time": time(18, 0),
        "timezone_name": "Europe/Berlin",
        "local_utc_offset_minutes": 60,
        "frequency_limit_per_window": 2,
        "frequency_window_hours": 24,
        "basis_note": "Recorded consent on file.",
    }
    values.update(overrides)
    return JurisdictionRule(**values)


async def _append_version(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    policy_version: str = "2026.12.1",
    rules: tuple[JurisdictionRule, ...] | None = None,
) -> CommunicationPolicyVersion:
    version = await append_policy_version(
        session,
        tenant_id=tenant.tenant_id,
        policy_version=policy_version,
        description="Synthetic test policy",
        effective_from=EFFECTIVE,
        rules=(_rule(),) if rules is None else rules,
        created_by_membership_id=tenant.membership_id,
    )
    await session.commit()
    return version


async def _append_evidence(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    status: EvidenceStatus = EvidenceStatus.GRANTED,
    captured_at: datetime = CAPTURED,
    evidence_ref: str = "consent-record:1",
) -> CommunicationPermissionEvidence:
    evidence = await append_permission_evidence(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier="synthetic@example.test",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        status=status,
        source=EvidenceSource.USER,
        captured_at=captured_at,
        evidence_ref=evidence_ref,
        policy_version="2026.12.1",
    )
    await session.commit()
    return evidence


@pytest.mark.parametrize(
    ("model", "column", "value"),
    [
        (CommunicationPolicyVersion, "description", "rewritten"),
        (CommunicationJurisdictionRule, "basis_note", "rewritten"),
        (CommunicationPermissionEvidence, "status", EvidenceStatus.REVOKED.value),
    ],
)
async def test_update_is_rejected_by_database_guard(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
    model: Any,
    column: str,
    value: object,
) -> None:
    tenant, _ = tenants
    await _append_version(session, tenant)
    if model is CommunicationPermissionEvidence:
        await _append_evidence(session, tenant)

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.execute(update(model).values({column: value}))


@pytest.mark.parametrize(
    "model",
    [CommunicationPolicyVersion, CommunicationJurisdictionRule, CommunicationPermissionEvidence],
)
async def test_delete_is_rejected_by_database_guard(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
    model: Any,
) -> None:
    tenant, _ = tenants
    await _append_version(session, tenant)
    if model is CommunicationPermissionEvidence:
        await _append_evidence(session, tenant)

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.execute(delete(model))


async def test_existing_policy_version_cannot_be_overwritten(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    original = await _append_version(session, tenant)
    original_hash = original.rules_hash

    with pytest.raises(PolicyVersionConflictError):
        async with session.begin_nested():
            await append_policy_version(
                session,
                tenant_id=tenant.tenant_id,
                policy_version="2026.12.1",
                description="Overwrite attempt",
                effective_from=EFFECTIVE,
                rules=(_rule(frequency_limit_per_window=99),),
                created_by_membership_id=tenant.membership_id,
            )

    # 旧版本保持原样；新规则没有被写入。
    versions = (
        await session.scalars(
            select(CommunicationPolicyVersion).where(
                CommunicationPolicyVersion.tenant_id == tenant.tenant_id
            )
        )
    ).all()
    assert len(versions) == 1
    assert versions[0].rules_hash == original_hash
    rule_count = await session.scalar(
        select(func.count())
        .select_from(CommunicationJurisdictionRule)
        .where(CommunicationJurisdictionRule.tenant_id == tenant.tenant_id)
    )
    assert rule_count == 1


async def test_appending_a_new_version_keeps_history(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    first = await _append_version(session, tenant, policy_version="2026.12.1")
    second = await _append_version(
        session,
        tenant,
        policy_version="2026.12.2",
        rules=(_rule(frequency_limit_per_window=5),),
    )

    versions = (
        await session.scalars(
            select(CommunicationPolicyVersion)
            .where(CommunicationPolicyVersion.tenant_id == tenant.tenant_id)
            .order_by(CommunicationPolicyVersion.policy_version)
        )
    ).all()
    assert [item.policy_version for item in versions] == ["2026.12.1", "2026.12.2"]
    assert first.rules_hash != second.rules_hash


async def test_revocation_is_a_new_evidence_row(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _append_evidence(session, tenant)
    await _append_evidence(
        session,
        tenant,
        status=EvidenceStatus.REVOKED,
        captured_at=datetime(2026, 12, 5, tzinfo=UTC),
        evidence_ref="revocation:2",
    )

    rows = (
        await session.scalars(
            select(CommunicationPermissionEvidence)
            .where(CommunicationPermissionEvidence.tenant_id == tenant.tenant_id)
            .order_by(CommunicationPermissionEvidence.captured_at)
        )
    ).all()
    assert [row.status for row in rows] == [
        EvidenceStatus.GRANTED,
        EvidenceStatus.REVOKED,
    ]


async def test_rule_cannot_reference_another_tenants_policy(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    first, second = tenants
    await _append_version(session, first, policy_version="2026.12.1")

    session.add(
        CommunicationJurisdictionRule(
            tenant_id=second.tenant_id,
            policy_version="2026.12.1",
            rule_id="cross-tenant",
            jurisdiction="DE",
            channel=CommunicationChannel.EMAIL,
            message_purpose=MessagePurpose.MARKETING,
            allowed=True,
            allowed_start_local_time=None,
            allowed_end_local_time=None,
            timezone_name="Europe/Berlin",
            local_utc_offset_minutes=60,
            frequency_limit_per_window=1,
            frequency_window_hours=24,
            basis_note="Cross tenant attempt.",
        )
    )
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.flush()


async def test_rules_round_trip_through_the_service(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    rules = (
        _rule(rule_id="b-rule"),
        _rule(rule_id="a-rule", jurisdiction="FR"),
    )
    await _append_version(session, tenant, rules=rules)

    loaded = await load_jurisdiction_rules(
        session,
        tenant_id=tenant.tenant_id,
        policy_version="2026.12.1",
    )

    assert tuple(rule.rule_id for rule in loaded) == ("a-rule", "b-rule")
    assert loaded[0].jurisdiction == "FR"
    assert loaded[1].timezone_name == "Europe/Berlin"


async def test_active_policy_version_never_falls_back_to_a_future_version(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _append_version(session, tenant, policy_version="2026.12.1")

    before = await load_active_policy_version(
        session,
        tenant_id=tenant.tenant_id,
        at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    after = await load_active_policy_version(
        session,
        tenant_id=tenant.tenant_id,
        at=datetime(2026, 12, 7, tzinfo=UTC),
    )

    assert before is None
    assert after is not None
    assert after.policy_version == "2026.12.1"


async def test_unknown_tenant_has_no_active_version(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    _, second = tenants
    await _append_version(session, tenants[0])

    active = await load_active_policy_version(
        session,
        tenant_id=second.tenant_id,
        at=datetime(2026, 12, 7, tzinfo=UTC),
    )

    assert active is None
