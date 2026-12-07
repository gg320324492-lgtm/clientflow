"""Fail-closed send gate (CF-064).

``evaluate_send_gate`` is pure: given :class:`SendGateInputs`, it returns a
deterministic :class:`SendGateDecision`. ``SendGate.evaluate`` loads the same
inputs from the database inside the caller's transaction and then delegates.

Check order (fixed, all checks always run and aggregate their blockers):

1. idempotency key present and well formed;
2. sender identity configured and verified;
3. workflow run/step not stopped;
4. permission evidence, jurisdiction rules, send window and frequency quota
   through :func:`backend.communication.policy.evaluate_send_permission`;
5. recipient not suppressed on this channel;
6. workspace emergency outbound pause is not active (CF-113).

Concurrency contract
--------------------

The gate acquires, in the caller's transaction, a ``SHARE`` lock on the
append-only evidence and suppression tables, the current emergency-pause state
table (CF-113) and ``SELECT ... FOR UPDATE`` on the workflow run and step rows.
Consequences, documented in ``docs/engineering/cf-064-send-gate.md`` and
``docs/engineering/cf-113-automation-pause.md``:

* a concurrent evidence revocation, suppression append or workflow state
  change cannot commit between the gate's read and the caller's commit: the
  writer blocks on the lock until the gate transaction ends, or the gate
  blocks behind a writer that committed first and therefore reads its result;
* this closes the check-to-commit window at the cost of serializing
  suppression/evidence writes behind in-flight gate transactions. Those
  transactions are short (reads only, no adapter call) and should stay so.

The gate never calls the adapter. A caller must still hold this transaction
until it has recorded its own decision, then commit before any external call.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.delivery.dto import (
    GATE_CHECK_ORDER,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    GateAuditSnapshot,
    GateBlocker,
    GateCheck,
    SenderIdentity,
    SendGateDecision,
    SendGateInputs,
    SendGateRequest,
    WorkflowGateContext,
)
from backend.communication.delivery.errors import (
    SendGateConfigurationError,
    SendGateLockError,
)
from backend.communication.models import CommunicationPermissionEvidence
from backend.communication.outbound.service import load_emergency_pause
from backend.communication.policy import (
    EvidenceSnapshot,
    PolicyVersionRef,
    ReasonCode,
    SendPermissionDecision,
    SendPermissionRequest,
    evaluate_send_permission,
)
from backend.communication.service import (
    load_active_policy_version,
    load_jurisdiction_rules,
    load_permission_evidence,
)
from backend.communication.suppression import (
    SuppressionDecision,
    normalize_recipient_identifier,
)
from backend.communication.suppression_service import is_suppressed
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)

_RUN_STOPPED_STATES: frozenset[WorkflowRunState] = frozenset(
    {
        WorkflowRunState.CANCELLED,
        WorkflowRunState.PERMANENTLY_FAILED,
        WorkflowRunState.WAITING_FOR_REVIEW,
    }
)
_STEP_STOPPED_STATES: frozenset[WorkflowStepRunState] = frozenset(
    {
        WorkflowStepRunState.CANCELLED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.NEEDS_REVIEW,
    }
)

_APPEND_ONLY_TABLES: tuple[str, ...] = (
    "communication_permission_evidence",
    "communication_suppression",
)

# Current-state control table: SHARE conflicts with the ROW EXCLUSIVE lock an
# INSERT/UPDATE takes, so a pause write cannot interleave with this transaction.
_CONTROL_STATE_TABLES: tuple[str, ...] = ("outbound_emergency_pause",)


class SenderIdentityResolver(Protocol):
    """Resolve the tenant's configured sender inside the gate transaction.

    Returning ``None`` means "not configured" and blocks the send. The resolver
    is injected so the gate stays independent of where the configuration
    lives; a later card can back it with a sending-domain table without
    touching the decision logic.
    """

    async def resolve(self, tenant_id: UUID) -> SenderIdentity | None: ...


class _UnconfiguredSenderResolver:
    """Default resolver: never fabricates a sender."""

    async def resolve(self, tenant_id: UUID) -> SenderIdentity | None:
        return None


def _blocker(check: GateCheck, reason: ReasonCode, detail: str) -> GateBlocker:
    return GateBlocker(check=check, reason=reason, detail=detail)


def _idempotency_blockers(operation_key: str | None) -> list[GateBlocker]:
    check = GateCheck.IDEMPOTENCY_KEY
    if operation_key is None:
        return [_blocker(check, ReasonCode.IDEMPOTENCY_KEY_MISSING, "no idempotency key")]
    if not operation_key or operation_key != operation_key.strip():
        return [
            _blocker(
                check,
                ReasonCode.IDEMPOTENCY_KEY_MISSING,
                "idempotency key is blank or has surrounding whitespace",
            )
        ]
    if len(operation_key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        return [
            _blocker(
                check,
                ReasonCode.IDEMPOTENCY_KEY_MISSING,
                "idempotency key is longer than 255 characters",
            )
        ]
    if any(ord(char) < 32 for char in operation_key):
        return [
            _blocker(
                check,
                ReasonCode.IDEMPOTENCY_KEY_MISSING,
                "idempotency key contains control characters",
            )
        ]
    return []


def _sender_blockers(sender: SenderIdentity | None) -> list[GateBlocker]:
    check = GateCheck.SENDER_IDENTITY
    if sender is None:
        return [_blocker(check, ReasonCode.SENDER_IDENTITY_MISSING, "no sender configured")]
    if not sender.verified:
        return [
            _blocker(
                check,
                ReasonCode.SENDER_IDENTITY_UNVERIFIED,
                "sender domain is not verified",
            )
        ]
    return []


def _workflow_blockers(
    workflow: WorkflowGateContext | None,
    unavailable_reason: ReasonCode | None,
) -> list[GateBlocker]:
    check = GateCheck.WORKFLOW_STATE
    if workflow is None:
        reason = unavailable_reason or ReasonCode.WORKFLOW_CONTEXT_MISSING
        return [
            _blocker(
                check,
                reason,
                "workflow run/step state is not available",
            )
        ]
    blockers: list[GateBlocker] = []
    if workflow.run_state in _RUN_STOPPED_STATES:
        blockers.append(
            _blocker(
                check,
                ReasonCode.WORKFLOW_RUN_STOPPED,
                f"workflow run state is {workflow.run_state.value}",
            )
        )
    if workflow.step_run_id is None or workflow.step_state is None:
        blockers.append(
            _blocker(
                check,
                ReasonCode.WORKFLOW_STEP_MISSING,
                "workflow step state is not available",
            )
        )
    elif workflow.step_state in _STEP_STOPPED_STATES:
        blockers.append(
            _blocker(
                check,
                ReasonCode.WORKFLOW_STEP_STOPPED,
                f"workflow step state is {workflow.step_state.value}",
            )
        )
    return blockers


def _permission_blockers(
    inputs: SendGateInputs,
    decision: SendPermissionDecision | None,
) -> list[GateBlocker]:
    check = GateCheck.PERMISSION
    if inputs.permission_request is None:
        reason = inputs.permission_unavailable_reason or ReasonCode.GATE_INPUT_MISSING
        return [_blocker(check, reason, "permission inputs are unavailable")]
    blockers: list[GateBlocker] = []
    if inputs.frequency_input_missing:
        blockers.append(
            _blocker(
                check,
                ReasonCode.FREQUENCY_INPUT_MISSING,
                "sent count for the frequency window is unavailable",
            )
        )
    if decision is not None:
        for reason in decision.reasons:
            blockers.append(_blocker(check, reason, f"policy reason: {reason.value}"))
    return blockers


def _suppression_blockers(suppression: SuppressionDecision | None) -> list[GateBlocker]:
    check = GateCheck.SUPPRESSION
    if suppression is None:
        return [
            _blocker(
                check,
                ReasonCode.SUPPRESSION_CHECK_UNAVAILABLE,
                "suppression history is unavailable",
            )
        ]
    if suppression.suppressed:
        reason = suppression.reason.value if suppression.reason is not None else "unknown"
        return [
            _blocker(
                check,
                ReasonCode.RECIPIENT_SUPPRESSED,
                f"recipient is suppressed ({reason})",
            )
        ]
    return []


def _emergency_pause_blockers(active: bool) -> list[GateBlocker]:
    check = GateCheck.EMERGENCY_PAUSE
    if not active:
        return []
    return [
        _blocker(
            check,
            ReasonCode.OUTBOUND_EMERGENCY_PAUSED,
            "workspace emergency outbound pause is active",
        )
    ]


def evaluate_send_gate(inputs: SendGateInputs) -> SendGateDecision:
    """Pure, deterministic decision. Never performs I/O.

    Every check runs regardless of earlier blockers, so a caller receives the
    complete list of independent reasons in :data:`GATE_CHECK_ORDER` order.
    There is no branch that returns ``allowed=True`` without all five checks
    having contributed either a pass or a blocker.
    """

    permission_decision: SendPermissionDecision | None = (
        evaluate_send_permission(inputs.permission_request)
        if inputs.permission_request is not None
        else None
    )

    blockers: list[GateBlocker] = []
    blockers.extend(_idempotency_blockers(inputs.operation_key))
    blockers.extend(_sender_blockers(inputs.sender))
    blockers.extend(_workflow_blockers(inputs.workflow, inputs.workflow_unavailable_reason))
    blockers.extend(_permission_blockers(inputs, permission_decision))
    blockers.extend(_suppression_blockers(inputs.suppression))
    blockers.extend(_emergency_pause_blockers(inputs.emergency_pause_active))

    snapshot = GateAuditSnapshot(
        checked=GATE_CHECK_ORDER,
        evaluated_at=inputs.now,
        policy_version=(
            inputs.permission_request.policy_version.policy_version
            if inputs.permission_request is not None
            else None
        ),
        policy_rules_hash=(
            inputs.permission_request.policy_version.rules_hash
            if inputs.permission_request is not None
            else None
        ),
        permission_allowed=(
            permission_decision.allowed if permission_decision is not None else None
        ),
        suppression_evaluated=inputs.suppression is not None,
        suppression_reason=(
            inputs.suppression.reason
            if inputs.suppression is not None and inputs.suppression.suppressed
            else None
        ),
        sender_verified=inputs.sender.verified if inputs.sender is not None else None,
        workflow_run_state=(inputs.workflow.run_state if inputs.workflow is not None else None),
        workflow_step_state=(inputs.workflow.step_state if inputs.workflow is not None else None),
        idempotency_key_present=bool(inputs.operation_key),
        emergency_pause_active=inputs.emergency_pause_active,
    )
    return SendGateDecision(
        allowed=not blockers,
        blockers=tuple(blockers),
        snapshot=snapshot,
    )


def _evidence_snapshots(
    rows: tuple[CommunicationPermissionEvidence, ...],
) -> tuple[EvidenceSnapshot, ...]:
    return tuple(
        EvidenceSnapshot(
            status=row.status,
            channel=row.channel,
            message_purpose=row.message_purpose,
            captured_at=row.captured_at,
            evidence_ref=row.evidence_ref,
            policy_version=row.policy_version,
        )
        for row in rows
    )


class SendGate:
    """Database-backed gate. All reads happen in the caller's transaction."""

    def __init__(self, *, sender_resolver: SenderIdentityResolver | None = None) -> None:
        self._sender_resolver: SenderIdentityResolver = (
            sender_resolver or _UnconfiguredSenderResolver()
        )

    async def _lock_append_only_tables(self, session: AsyncSession) -> None:
        """Block concurrent evidence/suppression/pause writes until this txn ends."""

        try:
            for table in (*_APPEND_ONLY_TABLES, *_CONTROL_STATE_TABLES):
                await session.execute(text(f"LOCK TABLE {table} IN SHARE MODE"))
        except SQLAlchemyError as error:
            raise SendGateLockError("could not acquire the send-gate lock") from error

    async def _load_workflow(
        self,
        session: AsyncSession,
        request: SendGateRequest,
    ) -> tuple[WorkflowGateContext | None, ReasonCode | None]:
        if request.workflow_run_id is None:
            return None, ReasonCode.WORKFLOW_CONTEXT_MISSING
        run = await session.scalar(
            select(WorkflowRun)
            .where(
                WorkflowRun.tenant_id == request.tenant_id,
                WorkflowRun.id == request.workflow_run_id,
            )
            .with_for_update()
        )
        if run is None:
            return None, ReasonCode.WORKFLOW_RUN_MISSING
        step_state: WorkflowStepRunState | None = None
        step_run_id = None
        if request.workflow_step_run_id is not None:
            step = await session.scalar(
                select(WorkflowStepRun)
                .where(
                    WorkflowStepRun.tenant_id == request.tenant_id,
                    WorkflowStepRun.run_id == run.id,
                    WorkflowStepRun.id == request.workflow_step_run_id,
                )
                .with_for_update()
            )
            if step is not None:
                step_run_id = step.id
                step_state = step.state
        return (
            WorkflowGateContext(
                run_id=run.id,
                run_state=run.state,
                step_run_id=step_run_id,
                step_state=step_state,
            ),
            None,
        )

    async def _load_sender(self, request: SendGateRequest) -> SenderIdentity | None:
        sender = await self._sender_resolver.resolve(request.tenant_id)
        if sender is not None and not isinstance(sender, SenderIdentity):
            raise SendGateConfigurationError("sender resolver returned an invalid value")
        return sender

    async def _build_permission_request(
        self,
        session: AsyncSession,
        request: SendGateRequest,
    ) -> tuple[SendPermissionRequest | None, ReasonCode | None, bool]:
        version = await load_active_policy_version(
            session, tenant_id=request.tenant_id, at=request.now
        )
        if version is None:
            return None, ReasonCode.POLICY_NOT_EFFECTIVE, False

        evidence_rows = await load_permission_evidence(
            session,
            tenant_id=request.tenant_id,
            recipient_identifier=normalize_recipient_identifier(request.recipient_identifier),
            channel=request.channel,
            message_purpose=request.message_purpose,
        )
        rules = await load_jurisdiction_rules(
            session,
            tenant_id=request.tenant_id,
            policy_version=version.policy_version,
        )
        missing_frequency = request.sent_count_in_window is None
        permission_request = SendPermissionRequest(
            purpose=request.message_purpose,
            channel=request.channel,
            recipient=request.recipient,
            now=request.now,
            evidence=_evidence_snapshots(evidence_rows),
            policy_version=PolicyVersionRef(
                policy_version=version.policy_version,
                rules_hash=version.rules_hash,
                effective_from=version.effective_from,
            ),
            jurisdiction_rules=rules,
            sent_count_in_window=request.sent_count_in_window or 0,
        )
        return permission_request, None, missing_frequency

    async def evaluate(
        self,
        session: AsyncSession,
        request: SendGateRequest,
    ) -> SendGateDecision:
        """Load every input in this transaction, then decide.

        The caller owns the transaction. It must not commit until it has
        consumed this decision, and the adapter call must happen after that
        commit. See the module docstring for the concurrency contract.
        """

        await self._lock_append_only_tables(session)

        sender = await self._load_sender(request)
        workflow, workflow_unavailable_reason = await self._load_workflow(session, request)
        (
            permission_request,
            permission_unavailable_reason,
            frequency_input_missing,
        ) = await self._build_permission_request(session, request)
        suppression = await is_suppressed(
            session,
            tenant_id=request.tenant_id,
            recipient_identifier=request.recipient_identifier,
            channel=request.channel,
            now=request.now,
        )
        emergency_pause_active = await load_emergency_pause(session, request.tenant_id)

        return evaluate_send_gate(
            SendGateInputs(
                operation_key=request.operation_key,
                sender=sender,
                workflow=workflow,
                workflow_unavailable_reason=workflow_unavailable_reason,
                permission_request=permission_request,
                permission_unavailable_reason=permission_unavailable_reason,
                frequency_input_missing=frequency_input_missing,
                suppression=suppression,
                emergency_pause_active=emergency_pause_active,
                now=request.now,
            )
        )
