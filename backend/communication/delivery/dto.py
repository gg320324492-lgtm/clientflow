"""Data transfer objects for the CF-064 send gate.

Everything here is a frozen Pydantic model. The models deliberately carry no
recipient address, no message body and no evidence text, so a decision and its
audit snapshot are safe to log and to return from an API boundary.

Two layers exist:

* :class:`SendGateInputs` is the *pure* input. It contains only values the
  caller already resolved (workflow states, suppression decision, permission
  request). :func:`backend.communication.delivery.gate.evaluate_send_gate`
  turns it into a :class:`SendGateDecision` deterministically.
* :class:`SendGateRequest` is the *database* input.
  :class:`backend.communication.delivery.gate.SendGate` loads the remaining
  values inside one transaction and then calls the pure function.

``MAX_IDEMPOTENCY_KEY_LENGTH`` mirrors
:data:`backend.integrations.email.dto.MAX_OPERATION_KEY_LENGTH` (CF-063). The
gate imports no provider code; the two constants must merely agree, and a test
asserts it.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.communication.models import (
    CommunicationChannel,
    MessagePurpose,
    SuppressionReason,
)
from backend.communication.policy import (
    ReasonCode,
    RecipientContext,
    SendPermissionRequest,
)
from backend.communication.suppression import SuppressionDecision
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepRunState,
)

MAX_IDEMPOTENCY_KEY_LENGTH = 255
"""Same limit the CF-063 email DTO enforces on ``operation_key``."""


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _require_aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value


class GateCheck(StrEnum):
    """The five checks the gate always performs.

    The enum order is the execution order and the order of
    :attr:`GateAuditSnapshot.checked`; blockers are emitted in it too.
    """

    IDEMPOTENCY_KEY = "idempotency_key"
    SENDER_IDENTITY = "sender_identity"
    WORKFLOW_STATE = "workflow_state"
    PERMISSION = "permission"
    SUPPRESSION = "suppression"
    EMERGENCY_PAUSE = "emergency_pause"


GATE_CHECK_ORDER: tuple[GateCheck, ...] = (
    GateCheck.IDEMPOTENCY_KEY,
    GateCheck.SENDER_IDENTITY,
    GateCheck.WORKFLOW_STATE,
    GateCheck.PERMISSION,
    GateCheck.SUPPRESSION,
    GateCheck.EMERGENCY_PAUSE,
)
"""Fixed execution order. Changing it changes the public audit contract."""


class SenderIdentity(_FrozenModel):
    """The configured sender for a tenant.

    A sender resolver produces this from the tenant's verified sending domain.
    The gate only accepts an explicitly ``verified`` identity; an address that
    is merely configured is not enough. No such table exists in this card, so
    the resolver is the seam a later card fills in.
    """

    address: str = Field(min_length=3, max_length=320)
    verified: bool
    verification_ref: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _single_addr_spec(self) -> SenderIdentity:
        address = self.address
        if address != address.strip():
            raise ValueError("sender address must not have surrounding whitespace")
        if any(char.isspace() for char in address) or any(ord(char) < 32 for char in address):
            raise ValueError("sender address contains whitespace or control characters")
        local_part, separator, domain = address.partition("@")
        if separator != "@" or not local_part or not domain or "@" in domain:
            raise ValueError("sender address is not a single RFC 5322 addr-spec")
        return self


class WorkflowGateContext(_FrozenModel):
    """The workflow run/step states the gate observed in the same transaction."""

    run_id: UUID
    run_state: WorkflowRunState
    step_run_id: UUID | None = None
    step_state: WorkflowStepRunState | None = None

    @model_validator(mode="after")
    def _step_pair(self) -> WorkflowGateContext:
        if (self.step_run_id is None) != (self.step_state is None):
            raise ValueError("step_run_id and step_state must both be set or both be None")
        return self


class GateBlocker(_FrozenModel):
    """One independent reason a send is refused.

    ``detail`` is a short, vendor-neutral explanation. It never contains the
    recipient identifier, an address, a message subject or an evidence body.
    """

    check: GateCheck
    reason: ReasonCode
    detail: str = Field(min_length=1, max_length=200)


class SendGateInputs(_FrozenModel):
    """Everything the pure decision needs. No I/O happens here."""

    operation_key: str | None = None
    sender: SenderIdentity | None = None
    workflow: WorkflowGateContext | None = None
    workflow_unavailable_reason: ReasonCode | None = None
    permission_request: SendPermissionRequest | None = None
    permission_unavailable_reason: ReasonCode | None = None
    frequency_input_missing: bool = False
    suppression: SuppressionDecision | None = None
    emergency_pause_active: bool
    now: datetime

    @model_validator(mode="after")
    def _aware_now(self) -> SendGateInputs:
        _require_aware(self.now, "now")
        if self.permission_request is not None and self.permission_unavailable_reason is not None:
            raise ValueError(
                "permission_unavailable_reason is only meaningful when permission_request is None"
            )
        if (
            self.workflow is None
            and self.workflow_unavailable_reason is not None
            and self.workflow_unavailable_reason
            not in (
                ReasonCode.WORKFLOW_CONTEXT_MISSING,
                ReasonCode.WORKFLOW_RUN_MISSING,
            )
        ):
            raise ValueError("unexpected workflow_unavailable_reason")
        return self


class GateAuditSnapshot(_FrozenModel):
    """What the gate looked at and which policy version it relied on.

    The snapshot is included on every decision, allowed or refused, so an audit
    can tell a missing input from a satisfied check.
    """

    checked: tuple[GateCheck, ...]
    evaluated_at: datetime
    policy_version: str | None = None
    policy_rules_hash: str | None = None
    permission_allowed: bool | None = None
    suppression_evaluated: bool
    suppression_reason: SuppressionReason | None = None
    sender_verified: bool | None = None
    workflow_run_state: WorkflowRunState | None = None
    workflow_step_state: WorkflowStepRunState | None = None
    idempotency_key_present: bool
    emergency_pause_active: bool = False

    @model_validator(mode="after")
    def _aware_evaluated_at(self) -> GateAuditSnapshot:
        _require_aware(self.evaluated_at, "evaluated_at")
        return self


class SendGateDecision(_FrozenModel):
    """The gate's answer. ``allowed`` is true exactly when no blocker exists."""

    allowed: bool
    blockers: tuple[GateBlocker, ...]
    snapshot: GateAuditSnapshot

    @model_validator(mode="after")
    def _allowed_matches_blockers(self) -> SendGateDecision:
        if self.allowed != (not self.blockers):
            raise ValueError("allowed must be exactly the absence of blockers")
        return self


class SendGateRequest(_FrozenModel):
    """The database-backed gate input supplied by the send path.

    ``tenant_id`` must come from server-side context, never from a request
    parameter. ``recipient_identifier`` is normalized before use and is never
    stored on a result object.
    """

    tenant_id: UUID
    operation_key: str | None
    recipient_identifier: str = Field(min_length=1)
    channel: CommunicationChannel
    message_purpose: MessagePurpose
    recipient: RecipientContext
    now: datetime
    workflow_run_id: UUID | None
    workflow_step_run_id: UUID | None
    sent_count_in_window: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _aware_now(self) -> SendGateRequest:
        _require_aware(self.now, "now")
        return self
