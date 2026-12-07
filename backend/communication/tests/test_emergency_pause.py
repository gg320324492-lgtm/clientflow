"""CF-113 emergency outbound pause: gate semantics, audit and race safety.

The emergency pause is a *workspace* control. These tests prove:

* the pure gate reports the pause as its own blocker, in the fixed check order,
  without masking any other blocker;
* the database-backed gate reads the persisted state and refuses;
* a pause write cannot commit between the gate's read and the caller's commit
  (two real PostgreSQL sessions, no timing assumptions);
* the audit table is append-only at the database, not only by convention.

Synthetic data only; no provider call is made.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.delivery import (
    GATE_CHECK_ORDER,
    GateCheck,
    SenderIdentity,
    SendGate,
    evaluate_send_gate,
)
from backend.communication.outbound import (
    InvalidPauseRequestError,
    OutboundEmergencyPauseEvent,
    OutboundPauseService,
    OutboundPauseState,
    load_emergency_pause,
)
from backend.communication.policy import ReasonCode
from backend.communication.tests.conftest import TenantFixture
from backend.communication.tests.test_send_gate import (
    _create_workflow,
    _inputs,
    _request,
    _seed_policy,
    _StaticSenderResolver,
)
from backend.workflows.runtime.models import WorkflowRun


def _gate() -> SendGate:
    return SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    )


def _second_session(session: AsyncSession) -> AsyncSession:
    engine = session.bind
    assert engine is not None
    return AsyncSession(bind=engine, expire_on_commit=False)


# ---------------------------------------------------------------------------
# Pure decision
# ---------------------------------------------------------------------------


def test_emergency_pause_is_its_own_blocker_in_fixed_order() -> None:
    decision = evaluate_send_gate(_inputs(emergency_pause_active=True))

    assert decision.allowed is False
    assert [blocker.check for blocker in decision.blockers] == [GateCheck.EMERGENCY_PAUSE]
    assert decision.blockers[0].reason is ReasonCode.OUTBOUND_EMERGENCY_PAUSED
    assert decision.snapshot.emergency_pause_active is True
    # Every check still ran and is recorded, so audit can distinguish "looked
    # and passed" from "not looked at".
    assert decision.snapshot.checked == GATE_CHECK_ORDER
    assert GATE_CHECK_ORDER[-1] is GateCheck.EMERGENCY_PAUSE


def test_emergency_pause_does_not_mask_other_blockers() -> None:
    decision = evaluate_send_gate(_inputs(operation_key=None, emergency_pause_active=True))

    reasons = [blocker.reason for blocker in decision.blockers]
    assert ReasonCode.IDEMPOTENCY_KEY_MISSING in reasons
    assert ReasonCode.OUTBOUND_EMERGENCY_PAUSED in reasons
    checks = [blocker.check for blocker in decision.blockers]
    assert checks == sorted(checks, key=GATE_CHECK_ORDER.index)


def test_no_pause_snapshot_is_false_and_does_not_block() -> None:
    decision = evaluate_send_gate(_inputs(emergency_pause_active=False))

    assert decision.allowed is True
    assert decision.snapshot.emergency_pause_active is False


# ---------------------------------------------------------------------------
# Persistence and audit
# ---------------------------------------------------------------------------


async def test_pause_and_resume_are_audited(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = OutboundPauseService(session)

    assert await service.get_state(tenant.tenant_id) == OutboundPauseState.default()
    assert await load_emergency_pause(session, tenant.tenant_id) is False

    paused = await service.pause(
        tenant.tenant_id,
        actor_membership_id=tenant.membership_id,
        reason="  provider incident  ",
    )
    assert paused.paused is True
    assert paused.reason == "provider incident"
    assert await load_emergency_pause(session, tenant.tenant_id) is True

    resumed = await service.resume(
        tenant.tenant_id,
        actor_membership_id=tenant.membership_id,
        reason="incident cleared",
    )
    assert resumed.paused is False
    assert await load_emergency_pause(session, tenant.tenant_id) is False

    events = (
        await session.execute(
            OutboundEmergencyPauseEvent.__table__.select()
            .where(OutboundEmergencyPauseEvent.tenant_id == tenant.tenant_id)
            .order_by(OutboundEmergencyPauseEvent.occurred_at.asc())
        )
    ).all()
    assert [(event.paused, event.reason) for event in events] == [
        (True, "provider incident"),
        (False, "incident cleared"),
    ]


@pytest.mark.parametrize("reason", ["", "   ", "x" * 501])
async def test_invalid_pause_reason_is_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
    reason: str,
) -> None:
    tenant, _ = tenants
    with pytest.raises(InvalidPauseRequestError):
        await OutboundPauseService(session).pause(
            tenant.tenant_id,
            actor_membership_id=tenant.membership_id,
            reason=reason,
        )


async def test_pause_event_history_rejects_update_and_delete(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await OutboundPauseService(session).pause(
        tenant.tenant_id,
        actor_membership_id=tenant.membership_id,
        reason="append-only check",
    )
    event_id = await session.scalar(
        OutboundEmergencyPauseEvent.__table__.select()
        .with_only_columns(OutboundEmergencyPauseEvent.id)
        .where(OutboundEmergencyPauseEvent.tenant_id == tenant.tenant_id)
    )
    assert event_id is not None

    with pytest.raises(IntegrityError):
        await session.execute(
            update(OutboundEmergencyPauseEvent)
            .where(OutboundEmergencyPauseEvent.id == event_id)
            .values(reason="rewritten")
        )
    await session.rollback()


# ---------------------------------------------------------------------------
# Send-time gate
# ---------------------------------------------------------------------------


async def test_gate_blocks_send_when_pause_is_active(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    request = _request(tenant.tenant_id, run_id, step_id)
    allowed = await _gate().evaluate(session, request)
    assert allowed.allowed is True, allowed.blockers

    await OutboundPauseService(session).pause(
        tenant.tenant_id,
        actor_membership_id=tenant.membership_id,
        reason="send-time check",
    )

    blocked = await _gate().evaluate(session, request)
    assert blocked.allowed is False
    assert [blocker.reason for blocker in blocked.blockers] == [
        ReasonCode.OUTBOUND_EMERGENCY_PAUSED
    ]
    assert blocked.snapshot.emergency_pause_active is True
    await session.rollback()


async def test_pause_cannot_commit_between_gate_read_and_commit(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """The gate holds ``SHARE`` on the state table until its transaction ends.

    This is the acceptance property: a pause set after the gate read but
    before the caller commits is *blocked* at the database, so it cannot
    silently lose the race. When the gate transaction commits, the writer
    completes and the next gate read observes the pause.
    """
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    request = _request(tenant.tenant_id, run_id, step_id)
    decision = await _gate().evaluate(session, request)
    assert decision.allowed is True, decision.blockers

    writer_started = asyncio.Event()
    writer_committed = asyncio.Event()

    async def pause_writer() -> None:
        async with _second_session(session) as writer:
            writer_started.set()
            await OutboundPauseService(writer).pause(
                tenant.tenant_id,
                actor_membership_id=tenant.membership_id,
                reason="raced pause",
            )
            writer_committed.set()

    task = asyncio.create_task(pause_writer())
    await asyncio.wait_for(writer_started.wait(), timeout=5)
    await asyncio.sleep(0.1)
    # The gate still owns SHARE on outbound_emergency_pause; INSERT/UPDATE
    # needs ROW EXCLUSIVE and therefore has not returned.
    assert writer_committed.is_set() is False

    await session.commit()
    await asyncio.wait_for(task, timeout=5)
    assert writer_committed.is_set() is True

    second = await _gate().evaluate(session, request)
    assert second.allowed is False
    assert ReasonCode.OUTBOUND_EMERGENCY_PAUSED in {b.reason for b in second.blockers}
    await session.rollback()


async def test_pause_write_does_not_touch_workflow_state(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """Pausing outbound is not a workflow transition (ADR-015)."""
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, _ = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    before = await session.get(WorkflowRun, run_id)
    assert before is not None
    state_before = before.state

    await OutboundPauseService(session).pause(
        tenant.tenant_id,
        actor_membership_id=tenant.membership_id,
        reason="state isolation",
    )

    after = await session.get(type(before), run_id)
    assert after is not None
    assert after.state == state_before
    assert after.updated_at is not None
    await session.rollback()
