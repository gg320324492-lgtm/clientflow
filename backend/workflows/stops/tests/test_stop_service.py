"""Follow-up stop service behaviour against a real PostgreSQL schema (CF-065).

Covers: stop row + cancelled run + audit event in one transaction; replay
dedupe; out-of-order arrival; concurrent identical delivery; cross-tenant
isolation; and the CF-064 send-gate end-to-end assertion.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.communication.delivery import SenderIdentity, SendGate
from backend.communication.models import (
    CommunicationChannel,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.policy import ReasonCode
from backend.communication.suppression_service import append_suppression
from backend.communication.tests.test_send_gate import (
    NOW,
    POLICY_VERSION,
    _request,
    _seed_policy,
    _StaticSenderResolver,
)
from backend.leads.domain.models import LeadActivityEvent
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.stops.dto import FollowupStopEvent
from backend.workflows.stops.errors import (
    FollowupStopLeadNotFoundError,
    FollowupStopRunNotFoundError,
    InvalidFollowupStopError,
)
from backend.workflows.stops.models import (
    FollowupStop,
    FollowupStopReason,
    FollowupStopSource,
)
from backend.workflows.stops.service import FollowupStopService
from backend.workflows.stops.tests.conftest import LeadFixture

T0 = NOW - timedelta(hours=2)


async def _create_run(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    state: WorkflowRunState = WorkflowRunState.RUNNING,
) -> tuple[UUID, UUID]:
    definition = WorkflowDefinition(
        tenant_id=tenant_id,
        key=f"stop-{uuid4().hex[:12]}",
        name="Follow-up stop test workflow",
        status=WorkflowDefinitionStatus.ACTIVE,
    )
    session.add(definition)
    await session.flush()
    version = WorkflowVersion(
        tenant_id=tenant_id,
        workflow_id=definition.id,
        version_number=1,
        graph_json={"schema_version": 1, "nodes": [], "edges": []},
        checksum="c" * 64,
        status=WorkflowVersionStatus.DRAFT,
    )
    session.add(version)
    await session.flush()
    run = WorkflowRun(
        tenant_id=tenant_id,
        workflow_id=definition.id,
        workflow_version_id=version.id,
        lead_id=lead_id,
        state=state,
        correlation_id=f"stop-{uuid4().hex[:12]}",
    )
    session.add(run)
    await session.flush()
    step = WorkflowStepRun(
        tenant_id=tenant_id,
        run_id=run.id,
        node_id="send-email",
        node_type="email.send",
        state=WorkflowStepRunState.RUNNING,
        attempt_count=0,
    )
    session.add(step)
    await session.flush()
    return run.id, step.id


def _event(
    org: LeadFixture,
    *,
    reason: FollowupStopReason = FollowupStopReason.MANUAL_PAUSE,
    source: FollowupStopSource = FollowupStopSource.USER,
    key: str | None = None,
    occurred_at: datetime | None = None,
    run_id: UUID | None = None,
    summary: str | None = "operator paused follow-up",
) -> FollowupStopEvent:
    return FollowupStopEvent(
        tenant_id=org.tenant_id,
        lead_id=org.lead_id,
        reason=reason,
        source=source,
        idempotency_key=key or f"event-{uuid4().hex}",
        occurred_at=occurred_at or NOW,
        workflow_run_id=run_id,
        audit_summary=summary,
    )


async def _activity_count(session: AsyncSession, org: LeadFixture) -> int:
    result = await session.execute(
        select(func.count())
        .select_from(LeadActivityEvent)
        .where(
            LeadActivityEvent.tenant_id == org.tenant_id,
            LeadActivityEvent.lead_id == org.lead_id,
        )
    )
    return int(result.scalar_one())


async def test_stop_records_row_cancels_run_and_appends_audit(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    run_id, _ = await _create_run(session, tenant_id=org.tenant_id, lead_id=org.lead_id)
    await session.commit()

    outcome = await FollowupStopService(session).register(
        _event(
            org, reason=FollowupStopReason.REPLY, source=FollowupStopSource.PROVIDER, run_id=run_id
        )
    )
    await session.commit()

    assert outcome.duplicate is False
    assert outcome.record.workflow_run_id == run_id
    assert outcome.record.reason is FollowupStopReason.REPLY
    assert outcome.record.source is FollowupStopSource.PROVIDER

    run = await session.get(WorkflowRun, run_id)
    assert run is not None
    assert run.state is WorkflowRunState.CANCELLED
    assert run.finished_at is not None
    assert await _activity_count(session, org) == 1
    activity = (
        await session.execute(
            select(LeadActivityEvent).where(LeadActivityEvent.lead_id == org.lead_id)
        )
    ).scalar_one()
    assert activity.payload_metadata is not None
    assert activity.payload_metadata["kind"] == "followup_stop"
    assert activity.payload_metadata["reason"] == "reply"


async def test_duplicate_event_returns_existing_without_second_row(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    run_id, _ = await _create_run(session, tenant_id=org.tenant_id, lead_id=org.lead_id)
    await session.commit()

    event = _event(org, key="same-event", run_id=run_id)
    first = await FollowupStopService(session).register(event)
    await session.commit()
    second = await FollowupStopService(session).register(event)
    await session.commit()

    assert first.duplicate is False
    assert second.duplicate is True
    assert first.record.id == second.record.id
    count = await session.execute(
        select(func.count()).select_from(FollowupStop).where(FollowupStop.lead_id == org.lead_id)
    )
    assert int(count.scalar_one()) == 1
    assert await _activity_count(session, org) == 1


async def test_late_unsubscribe_is_not_lost_after_earlier_manual_pause(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    run_id, _ = await _create_run(session, tenant_id=org.tenant_id, lead_id=org.lead_id)
    await session.commit()

    pause_at = NOW
    unsubscribe_at = NOW - timedelta(minutes=5)
    service = FollowupStopService(session)
    await service.register(
        _event(
            org,
            reason=FollowupStopReason.MANUAL_PAUSE,
            key="manual-pause",
            occurred_at=pause_at,
            run_id=run_id,
        )
    )
    await session.commit()

    # The older unsubscribe event arrives afterwards under a different key.
    outcome = await service.register(
        _event(
            org,
            reason=FollowupStopReason.UNSUBSCRIBE,
            source=FollowupStopSource.PROVIDER,
            key="late-unsubscribe",
            occurred_at=unsubscribe_at,
            run_id=run_id,
        )
    )
    await session.commit()

    assert outcome.duplicate is False
    records = await service.list_for_lead(org.tenant_id, org.lead_id)
    assert [record.reason for record in records] == [
        FollowupStopReason.MANUAL_PAUSE,
        FollowupStopReason.UNSUBSCRIBE,
    ]
    run = await session.get(WorkflowRun, run_id)
    assert run is not None
    assert run.state is WorkflowRunState.CANCELLED
    assert await _activity_count(session, org) == 2


async def test_timeline_sorts_by_occurred_at_regardless_of_arrival_order(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    service = FollowupStopService(session)
    times = {
        "first": NOW - timedelta(hours=3),
        "second": NOW - timedelta(hours=2),
        "third": NOW - timedelta(hours=1),
    }
    # Arrival order deliberately differs from event order.
    for label in ("second", "third", "first"):
        await service.register(
            _event(
                org,
                key=f"order-{label}",
                occurred_at=times[label],
                summary=f"stop {label}",
            )
        )
        await session.commit()

    records = await service.list_for_lead(org.tenant_id, org.lead_id)
    assert [record.audit_summary for record in records] == [
        "stop third",
        "stop second",
        "stop first",
    ]
    assert len(records) == 3


async def test_concurrent_identical_delivery_writes_one_row(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    run_id, _ = await _create_run(session, tenant_id=org.tenant_id, lead_id=org.lead_id)
    await session.commit()

    engine = session.bind
    assert engine is not None
    factory = async_sessionmaker(engine, expire_on_commit=False)
    event = _event(org, key="concurrent-event", run_id=run_id)

    async def deliver() -> bool:
        async with factory() as competing:
            outcome = await FollowupStopService(competing).register(event)
            await competing.commit()
            return outcome.duplicate

    duplicates = await asyncio.gather(deliver(), deliver())

    assert sorted(duplicates) == [False, True]
    count = await session.execute(
        select(func.count()).select_from(FollowupStop).where(FollowupStop.lead_id == org.lead_id)
    )
    assert int(count.scalar_one()) == 1
    assert await _activity_count(session, org) == 1


async def test_stop_rejects_foreign_lead_and_foreign_run(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, other = leads
    other_run, _ = await _create_run(session, tenant_id=other.tenant_id, lead_id=other.lead_id)
    await session.commit()

    service = FollowupStopService(session)
    with pytest.raises(FollowupStopLeadNotFoundError):
        await service.register(
            FollowupStopEvent(
                tenant_id=org.tenant_id,
                lead_id=other.lead_id,
                reason=FollowupStopReason.POLICY_STOP,
                source=FollowupStopSource.SYSTEM,
                idempotency_key="cross-tenant-lead",
                occurred_at=NOW,
            )
        )
    with pytest.raises(FollowupStopRunNotFoundError):
        await service.register(_event(org, key="cross-tenant-run", run_id=other_run))


async def test_naive_occurred_at_is_rejected(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    with pytest.raises(InvalidFollowupStopError):
        await FollowupStopService(session).register(
            _event(
                org,
                key="naive-time",
                occurred_at=datetime(2026, 12, 7, 12, 0),
            )
        )


async def test_send_gate_blocks_stopped_run(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    await _seed_policy(session, org.tenant_id)
    run_id, step_id = await _create_run(session, tenant_id=org.tenant_id, lead_id=org.lead_id)
    await session.commit()

    await FollowupStopService(session).register(
        _event(org, reason=FollowupStopReason.REPLY, run_id=run_id)
    )
    await session.commit()

    decision = await SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    ).evaluate(session, _request(org.tenant_id, run_id, step_id))

    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_RUN_STOPPED in {blocker.reason for blocker in decision.blockers}
    assert ReasonCode.RECIPIENT_SUPPRESSED not in {blocker.reason for blocker in decision.blockers}


async def test_unsubscribe_stop_and_suppression_both_block_send(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    await _seed_policy(session, org.tenant_id)
    run_id, step_id = await _create_run(session, tenant_id=org.tenant_id, lead_id=org.lead_id)
    await session.commit()

    # CF-108 writes the suppression row for an unsubscribe delivery; CF-065
    # records the stop. The gate must report both independent blockers.
    await append_suppression(
        session,
        tenant_id=org.tenant_id,
        recipient_identifier="Recipient@Example.Test",
        channel=CommunicationChannel.EMAIL,
        reason=SuppressionReason.UNSUBSCRIBED,
        source=EvidenceSource.PROVIDER,
        captured_at=NOW - timedelta(minutes=1),
        evidence_ref="provider-event-synthetic",
        policy_version=POLICY_VERSION,
    )
    await FollowupStopService(session).register(
        _event(
            org,
            reason=FollowupStopReason.UNSUBSCRIBE,
            source=FollowupStopSource.PROVIDER,
            run_id=run_id,
        )
    )
    await session.commit()

    decision = await SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    ).evaluate(session, _request(org.tenant_id, run_id, step_id))

    reasons = {blocker.reason for blocker in decision.blockers}
    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_RUN_STOPPED in reasons
    assert ReasonCode.RECIPIENT_SUPPRESSED in reasons


async def test_stop_without_run_records_lead_level_event(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    org, _ = leads
    outcome = await FollowupStopService(session).register(
        _event(org, reason=FollowupStopReason.POLICY_STOP, source=FollowupStopSource.SYSTEM)
    )
    await session.commit()

    assert outcome.record.workflow_run_id is None
    assert outcome.record.occurred_at.tzinfo is not None
    assert outcome.record.occurred_at.utcoffset() == timedelta(0)
    assert await _activity_count(session, org) == 1


async def test_stop_uses_existing_cancelled_state_not_a_new_enum(
    session: AsyncSession, leads: tuple[LeadFixture, LeadFixture]
) -> None:
    """The stop service must not introduce a second stopped-state vocabulary."""
    org, _ = leads
    run_id, _ = await _create_run(
        session,
        tenant_id=org.tenant_id,
        lead_id=org.lead_id,
        state=WorkflowRunState.WAITING,
    )
    await session.commit()

    await FollowupStopService(session).register(_event(org, key="mapping-check", run_id=run_id))
    await session.commit()

    run = await session.get(WorkflowRun, run_id)
    assert run is not None
    assert run.state is WorkflowRunState.CANCELLED
    assert run.state.value == "cancelled"
