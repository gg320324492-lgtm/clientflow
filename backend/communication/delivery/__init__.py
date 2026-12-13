"""Send-time delivery gate (CF-064).

This package sits between a workflow step that wants to send an email and the
provider-neutral :class:`backend.integrations.email.ports.EmailAdapterPort`.
It does **not** call an adapter, open a network connection or expose an HTTP
endpoint. It answers one question, immediately before a send:

    Given everything the database, the policy engine and the caller can see
    right now, may this message be handed to the adapter?

The answer is :class:`~backend.communication.delivery.dto.SendGateDecision`:
``allowed`` plus every structured blocker. The pure decision lives in
:func:`backend.communication.delivery.gate.evaluate_send_gate`; the database
loader is :class:`backend.communication.delivery.gate.SendGate`.

Fail-closed rules that must not be relaxed:

* every check runs, even after an earlier one failed, so the result explains
  the complete refusal;
* a missing input is a blocker, never a skipped check;
* no code path defaults to ``allowed``;
* the gate never consults a model or a hard-coded jurisdiction default.
"""

from __future__ import annotations

from backend.communication.delivery.dto import (
    GATE_CHECK_ORDER,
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
    SendBypassError,
    SendEntryError,
    SendGateConfigurationError,
    SendGateLockError,
)
from backend.communication.delivery.gate import (
    SenderIdentityResolver,
    SendGate,
    evaluate_send_gate,
)
from backend.communication.delivery.send import (
    GateEvaluator,
    SendAuthorization,
    SendPermit,
    SendRefused,
    authorize_send,
    dispatch_email,
)

__all__ = [
    "GATE_CHECK_ORDER",
    "GateAuditSnapshot",
    "GateBlocker",
    "GateCheck",
    "GateEvaluator",
    "SendAuthorization",
    "SendBypassError",
    "SendEntryError",
    "SendGate",
    "SendGateConfigurationError",
    "SendGateDecision",
    "SendGateInputs",
    "SendGateLockError",
    "SendGateRequest",
    "SendPermit",
    "SendRefused",
    "SenderIdentity",
    "SenderIdentityResolver",
    "WorkflowGateContext",
    "authorize_send",
    "dispatch_email",
    "evaluate_send_gate",
]
