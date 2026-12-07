"""CF-064 race tests: the check-to-commit window is closed by real locks.

These tests use two real PostgreSQL sessions and deliberately interleave them.
They prove three properties:

1. a concurrent unsubscribe write cannot slip between the gate's suppression
   read and the caller's commit;
2. the same holds for a direct ``append_suppression`` write;
3. a workflow cancellation cannot slip between the gate's run read and the
   caller's commit.

Each competing writer signals *before* its blocking statement and *after* it
returns. The test asserts the "after" signal is absent while the gate
transaction is still open. That is a direct demonstration that the write was
blocked, not a timing guess.

The gate does not call an adapter here; CF-063's fake adapters cover sending.
No network request is made.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.delivery import SenderIdentity, SendGate
from backend.communication.models import (
    CommunicationChannel,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.policy import ReasonCode
from backend.communication.suppression_service import (
    append_suppression,
    consume_unsubscribe_token,
    issue_unsubscribe_token,
)
from backend.communication.tests.conftest import TenantFixture
from backend.communication.tests.test_send_gate import (
    NOW,
    POLICY_VERSION,
    _create_workflow,
    _request,
    _seed_policy,
    _StaticSenderResolver,
)
from backend.workflows.runtime.models import WorkflowRun, WorkflowRunState

RECIPIENT = "recipient@example.test"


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


async def test_unsubscribe_cannot_commit_between_gate_pass_and_commit(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    issued = await issue_unsubscribe_token(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CommunicationChannel.EMAIL,
        issued_at=NOW - timedelta(minutes=10),
        expires_at=NOW + timedelta(days=1),
    )
    await session.commit()

    request = _request(tenant.tenant_id, run_id, step_id)
    decision = await _gate().evaluate(session, request)
    assert decision.allowed is True, decision.blockers

    writer_reached_insert = asyncio.Event()
    writer_committed = asyncio.Event()

    async def unsubscribe_writer() -> None:
        async with _second_session(session) as writer:
            token = await consume_unsubscribe_token(
                writer,
                tenant_id=tenant.tenant_id,
                token=issued.token,
                channel=CommunicationChannel.EMAIL,
                now=NOW,
            )
            writer_reached_insert.set()
            await append_suppression(
                writer,
                tenant_id=tenant.tenant_id,
                recipient_identifier=token.recipient_identifier,
                channel=CommunicationChannel.EMAIL,
                reason=SuppressionReason.UNSUBSCRIBED,
                source=EvidenceSource.USER,
                captured_at=NOW,
                evidence_ref=f"unsubscribe:{token.token_id}",
                policy_version=POLICY_VERSION,
            )
            writer_committed.set()
            await writer.commit()

    task = asyncio.create_task(unsubscribe_writer())
    await asyncio.wait_for(writer_reached_insert.wait(), timeout=5)
    await asyncio.sleep(0.1)
    # The gate still owns the SHARE lock, so the INSERT has not returned.
    assert writer_committed.is_set() is False

    await session.commit()
    await asyncio.wait_for(task, timeout=5)
    assert writer_committed.is_set() is True

    second = await _gate().evaluate(session, request)
    assert second.allowed is False
    assert ReasonCode.RECIPIENT_SUPPRESSED in {b.reason for b in second.blockers}
    await session.rollback()


async def test_direct_suppression_append_cannot_commit_between_gate_pass_and_commit(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    request = _request(tenant.tenant_id, run_id, step_id)
    decision = await _gate().evaluate(session, request)
    assert decision.allowed is True, decision.blockers

    writer_reached_insert = asyncio.Event()
    writer_committed = asyncio.Event()

    async def suppression_writer() -> None:
        async with _second_session(session) as writer:
            writer_reached_insert.set()
            await append_suppression(
                writer,
                tenant_id=tenant.tenant_id,
                recipient_identifier=RECIPIENT,
                channel=CommunicationChannel.EMAIL,
                reason=SuppressionReason.MANUAL,
                source=EvidenceSource.SYSTEM,
                captured_at=NOW,
                evidence_ref="manual-block-1",
                policy_version=POLICY_VERSION,
            )
            writer_committed.set()
            await writer.commit()

    task = asyncio.create_task(suppression_writer())
    await asyncio.wait_for(writer_reached_insert.wait(), timeout=5)
    await asyncio.sleep(0.1)
    assert writer_committed.is_set() is False

    await session.commit()
    await asyncio.wait_for(task, timeout=5)
    assert writer_committed.is_set() is True

    second = await _gate().evaluate(session, request)
    assert second.allowed is False
    assert ReasonCode.RECIPIENT_SUPPRESSED in {b.reason for b in second.blockers}
    await session.rollback()


async def test_workflow_cancel_cannot_commit_between_gate_pass_and_commit(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    request = _request(tenant.tenant_id, run_id, step_id)
    decision = await _gate().evaluate(session, request)
    assert decision.allowed is True, decision.blockers

    writer_reached_update = asyncio.Event()
    writer_committed = asyncio.Event()

    async def cancel_writer() -> None:
        async with _second_session(session) as writer:
            writer_reached_update.set()
            await writer.execute(
                update(WorkflowRun)
                .where(
                    WorkflowRun.tenant_id == tenant.tenant_id,
                    WorkflowRun.id == run_id,
                )
                .values(state=WorkflowRunState.CANCELLED, finished_at=NOW)
            )
            writer_committed.set()
            await writer.commit()

    task = asyncio.create_task(cancel_writer())
    await asyncio.wait_for(writer_reached_update.wait(), timeout=5)
    await asyncio.sleep(0.1)
    # The gate holds SELECT ... FOR UPDATE on this run row.
    assert writer_committed.is_set() is False

    await session.commit()
    await asyncio.wait_for(task, timeout=5)
    assert writer_committed.is_set() is True

    second = await _gate().evaluate(session, request)
    assert second.allowed is False
    assert ReasonCode.WORKFLOW_RUN_STOPPED in {b.reason for b in second.blockers}
    await session.rollback()


async def test_suppression_committed_before_gate_blocks_immediately(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """The other linearization: a writer that wins first is always observed."""

    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await append_suppression(
        session,
        tenant_id=tenant.tenant_id,
        recipient_identifier=RECIPIENT,
        channel=CommunicationChannel.EMAIL,
        reason=SuppressionReason.COMPLAINED,
        source=EvidenceSource.PROVIDER,
        captured_at=NOW,
        evidence_ref="complaint-1",
        policy_version=POLICY_VERSION,
    )
    await session.commit()

    decision = await _gate().evaluate(
        session,
        _request(tenant.tenant_id, run_id, step_id),
    )

    assert decision.allowed is False
    assert ReasonCode.RECIPIENT_SUPPRESSED in {b.reason for b in decision.blockers}
    await session.rollback()
