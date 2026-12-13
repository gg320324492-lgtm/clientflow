"""The only production email send entry (CF-184 / CF-181 M3).

``SendGate`` is fail-closed, but until this module existed nothing in the
production tree constructed it: the "every send passes the gate" rule was a
document contract only. This module closes that gap with a two-step entry and
an unforgeable permit:

1. :func:`authorize_send` constructs the gate (the only production
   ``SendGate()`` site), evaluates the caller's :class:`SendGateRequest` and
   returns either :class:`SendRefused` (normal, auditable refusal) or a
   :class:`SendPermit`.
2. :func:`dispatch_email` accepts **only** a permit minted by step 1 and hands
   the message to the provider-neutral adapter. It re-validates the permit at
   runtime and binds it to the message's operation key and recipient.

A caller cannot fabricate an allowed decision and pass it directly: a
``SendPermit`` constructor requires the module-private mint token, and
``dispatch_email`` re-checks type, token, ``allowed``, blockers, operation key
and recipient before any adapter call.

The permit deliberately carries no message body and only the normalized
recipient identifier the caller already passed to the gate, so a permit is
still safe to log or persist alongside a decision.

Future retry or background-send paths must call :func:`authorize_send` again
per attempt. Do not cache a permit across attempts: the gate reads
suppression, pause and evidence state at evaluation time.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.delivery.dto import SendGateDecision, SendGateRequest
from backend.communication.delivery.errors import SendBypassError, SendEntryError
from backend.communication.delivery.gate import SendGate
from backend.communication.models import CommunicationChannel
from backend.integrations.email.dto import EmailSendRequest, EmailSendResult
from backend.integrations.email.ports import EmailAdapterPort

_MINT_TOKEN = object()
"""Identity token that only this module can pass to :class:`SendPermit`."""


class GateEvaluator(Protocol):
    """Minimal gate surface, so tests can inject a deterministic evaluator."""

    async def evaluate(
        self,
        session: AsyncSession,
        request: SendGateRequest,
    ) -> SendGateDecision: ...


class SendPermit:
    """Proof that the send gate allowed this tenant/operation/recipient.

    Constructing one directly raises :class:`SendBypassError`: only
    :func:`authorize_send` holds :data:`_MINT_TOKEN`.
    """

    __slots__ = (
        "_mint_token",
        "decision",
        "operation_key",
        "recipient_identifier",
        "tenant_id",
    )

    def __init__(
        self,
        *,
        _mint_token: object,
        decision: SendGateDecision,
        tenant_id: UUID,
        operation_key: str,
        recipient_identifier: str,
    ) -> None:
        if _mint_token is not _MINT_TOKEN:
            raise SendBypassError(
                "a send permit must be minted by authorize_send; "
                "constructing one directly is a gate bypass"
            )
        self._mint_token = _mint_token
        self.decision = decision
        self.tenant_id = tenant_id
        self.operation_key = operation_key
        self.recipient_identifier = recipient_identifier

    def __repr__(self) -> str:
        return f"SendPermit(tenant_id={self.tenant_id!r}, operation_key={self.operation_key!r})"


class SendRefused:
    """A gate refusal. Normal outcome; the decision explains every blocker."""

    __slots__ = ("decision",)

    def __init__(self, decision: SendGateDecision) -> None:
        self.decision = decision

    def __repr__(self) -> str:
        return f"SendRefused(blockers={len(self.decision.blockers)})"


SendAuthorization = SendPermit | SendRefused


async def authorize_send(
    session: AsyncSession,
    request: SendGateRequest,
    *,
    gate: GateEvaluator | None = None,
) -> SendAuthorization:
    """Evaluate the send gate and return a permit or a refusal.

    ``gate`` is injectable for tests; production callers omit it, which is the
    only ``SendGate()`` construction in non-test code.
    """

    if request.channel is not CommunicationChannel.EMAIL:
        raise SendEntryError("authorize_send only handles the email channel")

    evaluator: GateEvaluator = gate or SendGate()
    decision = await evaluator.evaluate(session, request)

    if not decision.allowed:
        return SendRefused(decision)

    if decision.blockers:
        # Defensive: the decision model already guarantees allowed == no
        # blockers, but never mint a permit from an inconsistent value.
        raise SendEntryError("gate returned an allowed decision with blockers")
    if not request.operation_key:
        raise SendEntryError("an allowed send has no operation key to bind")

    return SendPermit(
        _mint_token=_MINT_TOKEN,
        decision=decision,
        tenant_id=request.tenant_id,
        operation_key=request.operation_key,
        recipient_identifier=_normalize_recipient(request.recipient_identifier),
    )


async def dispatch_email(
    permit: SendPermit,
    message: EmailSendRequest,
    adapter: EmailAdapterPort,
) -> EmailSendResult:
    """Send one gate-approved email. This is the only adapter call site.

    The runtime checks below make a forged or stale permit fail closed even if
    a future caller ignores the type signature.
    """

    _require_minted_permit(permit)

    if message.operation_key != permit.operation_key:
        raise SendBypassError("message operation key does not match the gate-approved send")
    if _normalize_recipient(message.recipient.email) != permit.recipient_identifier:
        raise SendBypassError("message recipient does not match the gate-approved recipient")

    return await adapter.send_email(message)


def _require_minted_permit(permit: object) -> None:
    if type(permit) is not SendPermit:
        raise SendBypassError("dispatch_email requires a gate-issued SendPermit")
    minted = permit
    if minted._mint_token is not _MINT_TOKEN:
        raise SendBypassError("send permit was not minted by authorize_send")
    if not minted.decision.allowed or minted.decision.blockers:
        raise SendBypassError("send permit carries a refused gate decision")


def _normalize_recipient(value: str) -> str:
    return value.strip().casefold()


__all__ = [
    "GateEvaluator",
    "SendAuthorization",
    "SendPermit",
    "SendRefused",
    "authorize_send",
    "dispatch_email",
]
