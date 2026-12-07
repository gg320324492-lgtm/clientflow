"""CF-064 send gate: pure decision and database-backed evaluation.

The pure half needs no database and exhausts every branch. The database half
reuses the communication schema fixture and proves that the loader feeds the
pure function the same policy, evidence, suppression and workflow facts the
send path sees in production.

Synthetic data only: no real addresses, credentials or network calls.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.definitions.models  # noqa: F401  (workflow_definition/version)
import backend.workflows.operations.models  # noqa: F401  (external_operation)
import backend.workflows.runtime.models  # noqa: F401  (workflow_run/step)
from backend.communication.delivery import (
    GATE_CHECK_ORDER,
    SenderIdentity,
    SendGate,
    SendGateDecision,
    SendGateInputs,
    SendGateRequest,
    WorkflowGateContext,
    evaluate_send_gate,
)
from backend.communication.delivery.dto import MAX_IDEMPOTENCY_KEY_LENGTH
from backend.communication.models import (
    CommunicationChannel,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
    SuppressionReason,
)
from backend.communication.policy import (
    EvidenceSnapshot,
    JurisdictionRule,
    PolicyVersionRef,
    ReasonCode,
    RecipientContext,
    RecipientType,
    SendPermissionRequest,
)
from backend.communication.service import append_permission_evidence, append_policy_version
from backend.communication.suppression import NOT_SUPPRESSED, SuppressionDecision
from backend.communication.tests.conftest import TenantFixture
from backend.integrations.email.dto import MAX_OPERATION_KEY_LENGTH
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

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
POLICY_VERSION = "policy-2026.12"
RULES_HASH = "a" * 64
TENANT_ID = UUID("11111111-1111-1111-1111-111111111111")


def _rule(
    *,
    allowed: bool = True,
    start: time | None = None,
    end: time | None = None,
    limit: int = 10,
    window_hours: int = 24,
) -> JurisdictionRule:
    return JurisdictionRule(
        rule_id="de-marketing-email",
        jurisdiction="DE",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        allowed=allowed,
        allowed_start_local_time=start,
        allowed_end_local_time=end,
        timezone_name="Europe/Berlin",
        local_utc_offset_minutes=60,
        frequency_limit_per_window=limit,
        frequency_window_hours=window_hours,
        basis_note="synthetic rule for send-gate tests",
    )


def _permission_request(
    *,
    status: EvidenceStatus = EvidenceStatus.GRANTED,
    rules: tuple[JurisdictionRule, ...] | None = None,
    sent_count: int = 0,
    now: datetime = NOW,
) -> SendPermissionRequest:
    return SendPermissionRequest(
        purpose=MessagePurpose.MARKETING,
        channel=CommunicationChannel.EMAIL,
        recipient=RecipientContext(
            jurisdiction="DE",
            recipient_type=RecipientType.BUSINESS,
        ),
        now=now,
        evidence=(
            EvidenceSnapshot(
                status=status,
                channel=CommunicationChannel.EMAIL,
                message_purpose=MessagePurpose.MARKETING,
                captured_at=now - timedelta(hours=1),
                evidence_ref="evidence-1",
                policy_version=POLICY_VERSION,
            ),
        ),
        policy_version=PolicyVersionRef(
            policy_version=POLICY_VERSION,
            rules_hash=RULES_HASH,
            effective_from=now - timedelta(days=30),
        ),
        jurisdiction_rules=rules if rules is not None else (_rule(),),
        sent_count_in_window=sent_count,
    )


def _workflow(
    *,
    run_state: WorkflowRunState = WorkflowRunState.RUNNING,
    step_state: WorkflowStepRunState | None = WorkflowStepRunState.RUNNING,
) -> WorkflowGateContext:
    return WorkflowGateContext(
        run_id=uuid4(),
        run_state=run_state,
        step_run_id=uuid4() if step_state is not None else None,
        step_state=step_state,
    )


def _inputs(**overrides: object) -> SendGateInputs:
    values: dict[str, object] = {
        "operation_key": "email:tenant:run:step:1",
        "sender": SenderIdentity(address="sender@example.test", verified=True),
        "workflow": _workflow(),
        "permission_request": _permission_request(),
        "suppression": NOT_SUPPRESSED,
        "emergency_pause_active": False,
        "now": NOW,
    }
    values.update(overrides)
    return SendGateInputs(**values)


def _reasons(decision: SendGateDecision) -> set[ReasonCode]:
    return {blocker.reason for blocker in decision.blockers}


# ---------------------------------------------------------------------------
# Pure decision
# ---------------------------------------------------------------------------


def test_allowed_when_every_check_passes() -> None:
    decision = evaluate_send_gate(_inputs())

    assert decision.allowed is True
    assert decision.blockers == ()
    assert decision.snapshot.checked == GATE_CHECK_ORDER


def test_snapshot_records_policy_and_observed_state() -> None:
    decision = evaluate_send_gate(_inputs())

    snapshot = decision.snapshot
    assert snapshot.policy_version == POLICY_VERSION
    assert snapshot.policy_rules_hash == RULES_HASH
    assert snapshot.permission_allowed is True
    assert snapshot.suppression_evaluated is True
    assert snapshot.suppression_reason is None
    assert snapshot.sender_verified is True
    assert snapshot.workflow_run_state is WorkflowRunState.RUNNING
    assert snapshot.workflow_step_state is WorkflowStepRunState.RUNNING
    assert snapshot.idempotency_key_present is True
    assert snapshot.evaluated_at == NOW


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"operation_key": None}, ReasonCode.IDEMPOTENCY_KEY_MISSING),
        ({"operation_key": "  "}, ReasonCode.IDEMPOTENCY_KEY_MISSING),
        ({"sender": None}, ReasonCode.SENDER_IDENTITY_MISSING),
        (
            {"sender": SenderIdentity(address="sender@example.test", verified=False)},
            ReasonCode.SENDER_IDENTITY_UNVERIFIED,
        ),
        ({"workflow": None}, ReasonCode.WORKFLOW_CONTEXT_MISSING),
        ({"permission_request": None}, ReasonCode.GATE_INPUT_MISSING),
        ({"suppression": None}, ReasonCode.SUPPRESSION_CHECK_UNAVAILABLE),
    ],
)
def test_missing_input_never_allows(
    overrides: dict[str, object],
    expected: ReasonCode,
) -> None:
    decision = evaluate_send_gate(_inputs(**overrides))

    assert decision.allowed is False
    assert expected in _reasons(decision)


def test_workflow_unavailable_reason_can_mark_missing_run() -> None:
    decision = evaluate_send_gate(
        _inputs(
            workflow=None,
            workflow_unavailable_reason=ReasonCode.WORKFLOW_RUN_MISSING,
        )
    )

    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_RUN_MISSING in _reasons(decision)


@pytest.mark.parametrize(
    "run_state",
    [
        WorkflowRunState.CANCELLED,
        WorkflowRunState.PERMANENTLY_FAILED,
        WorkflowRunState.WAITING_FOR_REVIEW,
    ],
)
def test_stopped_run_blocks(run_state: WorkflowRunState) -> None:
    decision = evaluate_send_gate(_inputs(workflow=_workflow(run_state=run_state)))

    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_RUN_STOPPED in _reasons(decision)


@pytest.mark.parametrize(
    "step_state",
    [
        WorkflowStepRunState.CANCELLED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.NEEDS_REVIEW,
    ],
)
def test_stopped_step_blocks(step_state: WorkflowStepRunState) -> None:
    decision = evaluate_send_gate(_inputs(workflow=_workflow(step_state=step_state)))

    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_STEP_STOPPED in _reasons(decision)


def test_missing_step_blocks_even_with_running_run() -> None:
    decision = evaluate_send_gate(_inputs(workflow=_workflow(step_state=None)))

    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_STEP_MISSING in _reasons(decision)


@pytest.mark.parametrize(
    "status",
    [EvidenceStatus.REVOKED, EvidenceStatus.UNKNOWN],
)
def test_policy_reasons_pass_through(status: EvidenceStatus) -> None:
    decision = evaluate_send_gate(_inputs(permission_request=_permission_request(status=status)))

    assert decision.allowed is False
    assert decision.snapshot.permission_allowed is False
    assert ReasonCode.EVIDENCE_REVOKED in _reasons(
        decision
    ) or ReasonCode.EVIDENCE_UNKNOWN in _reasons(decision)


def test_outside_window_and_frequency_limits_are_reported() -> None:
    decision = evaluate_send_gate(
        _inputs(
            permission_request=_permission_request(
                rules=(_rule(start=time(9, 0), end=time(10, 0), limit=1),),
                sent_count=5,
                now=NOW,
            )
        )
    )

    reasons = _reasons(decision)
    assert decision.allowed is False
    assert ReasonCode.OUTSIDE_ALLOWED_WINDOW in reasons
    assert ReasonCode.FREQUENCY_LIMIT_EXCEEDED in reasons
    assert decision.snapshot.permission_allowed is False


def test_missing_frequency_input_blocks() -> None:
    decision = evaluate_send_gate(_inputs(frequency_input_missing=True))

    assert decision.allowed is False
    assert ReasonCode.FREQUENCY_INPUT_MISSING in _reasons(decision)


def test_suppressed_recipient_blocks() -> None:
    suppressed = SuppressionDecision(
        suppressed=True,
        reason=SuppressionReason.UNSUBSCRIBED,
        source=EvidenceSource.USER,
        captured_at=NOW - timedelta(minutes=5),
        suppression_id=uuid4(),
    )
    decision = evaluate_send_gate(_inputs(suppression=suppressed))

    assert decision.allowed is False
    assert ReasonCode.RECIPIENT_SUPPRESSED in _reasons(decision)
    assert decision.snapshot.suppression_reason is SuppressionReason.UNSUBSCRIBED


def test_aggregates_every_failure_in_fixed_order() -> None:
    suppressed = SuppressionDecision(
        suppressed=True,
        reason=SuppressionReason.COMPLAINED,
        source=EvidenceSource.PROVIDER,
        captured_at=NOW - timedelta(minutes=1),
        suppression_id=uuid4(),
    )
    decision = evaluate_send_gate(
        _inputs(
            operation_key=None,
            sender=None,
            workflow=_workflow(run_state=WorkflowRunState.CANCELLED),
            permission_request=_permission_request(status=EvidenceStatus.REVOKED),
            suppression=suppressed,
            emergency_pause_active=True,
        )
    )

    assert decision.allowed is False
    checks = [blocker.check for blocker in decision.blockers]
    assert checks == sorted(checks, key=GATE_CHECK_ORDER.index)
    reasons = _reasons(decision)
    assert {
        ReasonCode.IDEMPOTENCY_KEY_MISSING,
        ReasonCode.SENDER_IDENTITY_MISSING,
        ReasonCode.WORKFLOW_RUN_STOPPED,
        ReasonCode.EVIDENCE_REVOKED,
        ReasonCode.RECIPIENT_SUPPRESSED,
        ReasonCode.OUTBOUND_EMERGENCY_PAUSED,
    }.issubset(reasons)
    # Every distinct check produced at least one blocker.
    assert set(checks) == set(GATE_CHECK_ORDER)


def test_decision_is_deterministic() -> None:
    first = evaluate_send_gate(_inputs())
    second = evaluate_send_gate(_inputs())

    assert first == second


@pytest.mark.parametrize(
    "key",
    [
        "a" * (MAX_IDEMPOTENCY_KEY_LENGTH + 1),
        "email:with\ncontrol",
    ],
)
def test_invalid_idempotency_keys_block(key: str) -> None:
    decision = evaluate_send_gate(_inputs(operation_key=key))

    assert decision.allowed is False
    assert ReasonCode.IDEMPOTENCY_KEY_MISSING in _reasons(decision)


def test_key_at_the_length_limit_is_accepted() -> None:
    decision = evaluate_send_gate(_inputs(operation_key="a" * MAX_IDEMPOTENCY_KEY_LENGTH))

    assert decision.allowed is True


def test_idempotency_limit_matches_email_contract() -> None:
    assert MAX_IDEMPOTENCY_KEY_LENGTH == MAX_OPERATION_KEY_LENGTH


def test_decision_refuses_inconsistent_allowed_flag() -> None:
    from pydantic import ValidationError

    snapshot = evaluate_send_gate(_inputs()).snapshot
    with pytest.raises(ValidationError):
        SendGateDecision(
            allowed=False,
            blockers=(),
            snapshot=snapshot,
        )


# ---------------------------------------------------------------------------
# Database-backed evaluation
# ---------------------------------------------------------------------------


class _StaticSenderResolver:
    def __init__(self, sender: SenderIdentity | None) -> None:
        self._sender = sender

    async def resolve(self, tenant_id: UUID) -> SenderIdentity | None:
        return self._sender


async def _create_workflow(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    run_state: WorkflowRunState = WorkflowRunState.RUNNING,
    step_state: WorkflowStepRunState = WorkflowStepRunState.RUNNING,
) -> tuple[UUID, UUID]:
    definition = WorkflowDefinition(
        tenant_id=tenant_id,
        key=f"send-gate-{uuid4().hex[:12]}",
        name="Send gate test workflow",
        status=WorkflowDefinitionStatus.ACTIVE,
    )
    session.add(definition)
    await session.flush()
    version = WorkflowVersion(
        tenant_id=tenant_id,
        workflow_id=definition.id,
        version_number=1,
        graph_json={"schema_version": 1, "nodes": [], "edges": []},
        checksum="b" * 64,
        status=WorkflowVersionStatus.DRAFT,
    )
    session.add(version)
    await session.flush()
    run = WorkflowRun(
        tenant_id=tenant_id,
        workflow_id=definition.id,
        workflow_version_id=version.id,
        state=run_state,
        correlation_id=f"corr-{uuid4().hex[:12]}",
    )
    session.add(run)
    await session.flush()
    step = WorkflowStepRun(
        tenant_id=tenant_id,
        run_id=run.id,
        node_id="send-email",
        node_type="email.send",
        state=step_state,
        attempt_count=0,
    )
    session.add(step)
    await session.flush()
    return run.id, step.id


async def _seed_policy(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    revoked: bool = False,
) -> None:
    await append_policy_version(
        session,
        tenant_id=tenant_id,
        policy_version=POLICY_VERSION,
        description="send gate test policy",
        effective_from=NOW - timedelta(days=30),
        rules=(_rule(),),
    )
    await append_permission_evidence(
        session,
        tenant_id=tenant_id,
        recipient_identifier="recipient@example.test",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        status=EvidenceStatus.REVOKED if revoked else EvidenceStatus.GRANTED,
        source=EvidenceSource.USER,
        captured_at=NOW - timedelta(hours=2),
        evidence_ref="evidence-db-1",
        policy_version=POLICY_VERSION,
    )


def _request(
    tenant_id: UUID,
    run_id: UUID,
    step_id: UUID,
    *,
    operation_key: str | None = "email:tenant:run:step:1",
    sent_count: int | None = 0,
    now: datetime = NOW,
) -> SendGateRequest:
    return SendGateRequest(
        tenant_id=tenant_id,
        operation_key=operation_key,
        recipient_identifier="Recipient@Example.Test",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        recipient=RecipientContext(
            jurisdiction="DE",
            recipient_type=RecipientType.BUSINESS,
        ),
        now=now,
        workflow_run_id=run_id,
        workflow_step_run_id=step_id,
        sent_count_in_window=sent_count,
    )


async def test_database_gate_allows_a_fully_satisfied_send(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    gate = SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    )
    decision = await gate.evaluate(session, _request(tenant.tenant_id, run_id, step_id))

    assert decision.allowed is True, decision.blockers
    assert decision.snapshot.policy_version == POLICY_VERSION
    await session.rollback()


async def test_database_gate_blocks_revoked_evidence(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id, revoked=True)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    gate = SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    )
    decision = await gate.evaluate(session, _request(tenant.tenant_id, run_id, step_id))

    assert decision.allowed is False
    assert ReasonCode.EVIDENCE_REVOKED in _reasons(decision)
    await session.rollback()


async def test_database_gate_blocks_missing_sender_configuration(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    gate = SendGate()
    decision = await gate.evaluate(session, _request(tenant.tenant_id, run_id, step_id))

    assert decision.allowed is False
    assert ReasonCode.SENDER_IDENTITY_MISSING in _reasons(decision)
    await session.rollback()


async def test_database_gate_blocks_missing_workflow_row(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    await session.commit()

    gate = SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    )
    decision = await gate.evaluate(
        session,
        _request(tenant.tenant_id, uuid4(), uuid4()),
    )

    assert decision.allowed is False
    assert ReasonCode.WORKFLOW_RUN_MISSING in _reasons(decision)
    await session.rollback()


async def test_database_gate_blocks_when_frequency_count_is_unknown(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    await _seed_policy(session, tenant.tenant_id)
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    gate = SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    )
    decision = await gate.evaluate(
        session,
        _request(tenant.tenant_id, run_id, step_id, sent_count=None),
    )

    assert decision.allowed is False
    assert ReasonCode.FREQUENCY_INPUT_MISSING in _reasons(decision)
    await session.rollback()


async def test_database_gate_blocks_without_effective_policy(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    run_id, step_id = await _create_workflow(session, tenant_id=tenant.tenant_id)
    await session.commit()

    gate = SendGate(
        sender_resolver=_StaticSenderResolver(
            SenderIdentity(address="sender@example.test", verified=True)
        )
    )
    decision = await gate.evaluate(session, _request(tenant.tenant_id, run_id, step_id))

    assert decision.allowed is False
    assert ReasonCode.POLICY_NOT_EFFECTIVE in _reasons(decision)
    await session.rollback()
