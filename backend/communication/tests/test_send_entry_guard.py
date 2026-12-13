"""CF-184: the send gate is the only path to a provider adapter.

Two kinds of guard are asserted here:

* an architecture test that parses every production source file and fails if
  ``SendGate`` is instantiated anywhere except the send entry;
* runtime tests that a forged, absent or mismatched gate permit never reaches
  an adapter, including the case where a caller ignores the type signature.

Synthetic data only: no database, network or real addresses.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.delivery import (
    GATE_CHECK_ORDER,
    GateAuditSnapshot,
    GateBlocker,
    GateCheck,
    SendBypassError,
    SendEntryError,
    SendGateDecision,
    SendGateRequest,
    SendPermit,
    SendRefused,
    authorize_send,
    dispatch_email,
)
from backend.communication.models import CommunicationChannel, MessagePurpose
from backend.communication.policy import ReasonCode, RecipientContext
from backend.integrations.email.dto import (
    DeliveryState,
    EmailAddress,
    EmailDeliveryStatus,
    EmailSendRequest,
    EmailSendResult,
)
from backend.integrations.email.ports import EmailAdapterPort

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OPERATION_KEY = "email:11111111:run:step:1"
RECIPIENT = "Recipient@Example.test"

REPO_ROOT = Path(__file__).resolve().parents[3]
SEND_ENTRY = REPO_ROOT / "backend" / "communication" / "delivery" / "send.py"
PRODUCTION_DIRS = (REPO_ROOT / "backend", REPO_ROOT / "apps")


def _decision(*, allowed: bool) -> SendGateDecision:
    snapshot = GateAuditSnapshot(
        checked=GATE_CHECK_ORDER,
        evaluated_at=NOW,
        suppression_evaluated=True,
        idempotency_key_present=allowed,
    )
    blockers = (
        ()
        if allowed
        else (
            GateBlocker(
                check=GateCheck.IDEMPOTENCY_KEY,
                reason=ReasonCode.IDEMPOTENCY_KEY_MISSING,
                detail="no idempotency key",
            ),
        )
    )
    return SendGateDecision(allowed=allowed, blockers=blockers, snapshot=snapshot)


def _request(*, operation_key: str | None = OPERATION_KEY) -> SendGateRequest:
    return SendGateRequest(
        tenant_id=TENANT_ID,
        operation_key=operation_key,
        recipient_identifier=RECIPIENT,
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        recipient=RecipientContext(jurisdiction="DE"),
        now=NOW,
        workflow_run_id=None,
        workflow_step_run_id=None,
    )


@dataclass
class _FixedGate:
    """Deterministic gate stand-in; production wiring uses the real SendGate."""

    decision: SendGateDecision
    calls: list[SendGateRequest] = field(default_factory=list)

    async def evaluate(
        self,
        session: AsyncSession,
        request: SendGateRequest,
    ) -> SendGateDecision:
        del session
        self.calls.append(request)
        return self.decision


class _RecordingAdapter:
    def __init__(self) -> None:
        self.sent: list[EmailSendRequest] = []

    @property
    def adapter_name(self) -> str:
        return "recording"

    async def send_email(self, request: EmailSendRequest) -> EmailSendResult:
        self.sent.append(request)
        return EmailSendResult(
            provider_message_id="synthetic-message-id",
            state=DeliveryState.ACCEPTED,
            accepted_at=NOW,
        )

    async def get_delivery_status(self, provider_message_id: str) -> EmailDeliveryStatus:
        return EmailDeliveryStatus(
            provider_message_id=provider_message_id,
            state=DeliveryState.ACCEPTED,
            checked_at=NOW,
        )


def _message(*, operation_key: str = OPERATION_KEY, recipient: str = RECIPIENT) -> EmailSendRequest:
    return EmailSendRequest(
        operation_key=operation_key,
        sender=EmailAddress("sender@example.invalid"),
        recipient=EmailAddress(recipient),
        subject="Synthetic subject",
        text_body="Synthetic body",
    )


def _session() -> AsyncSession:
    return cast(AsyncSession, object())


def _production_sources() -> list[Path]:
    sources: list[Path] = []
    for root in PRODUCTION_DIRS:
        for path in root.rglob("*.py"):
            if "tests" in path.parts or path.name.startswith("test_"):
                continue
            sources.append(path)
    return sources


def _calls_send_gate_constructor(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "SendGate"
        ):
            return True
    return False


def test_send_gate_is_instantiated_only_in_the_send_entry() -> None:
    offenders = [
        path.relative_to(REPO_ROOT)
        for path in _production_sources()
        if path != SEND_ENTRY and _calls_send_gate_constructor(path)
    ]

    assert offenders == [], (
        "SendGate may only be constructed by backend/communication/delivery/send.py; "
        f"found in {offenders}"
    )


def test_send_permit_cannot_be_constructed_directly() -> None:
    with pytest.raises(SendBypassError):
        SendPermit(
            _mint_token=object(),
            decision=_decision(allowed=True),
            tenant_id=TENANT_ID,
            operation_key=OPERATION_KEY,
            recipient_identifier=RECIPIENT,
        )


async def test_dispatch_rejects_an_object_that_is_not_a_permit() -> None:
    adapter = _RecordingAdapter()

    with pytest.raises(SendBypassError):
        await dispatch_email(
            cast(SendPermit, object()),
            _message(),
            cast(EmailAdapterPort, adapter),
        )

    assert adapter.sent == []


async def test_dispatch_rejects_a_refusal_even_if_cast_to_permit() -> None:
    adapter = _RecordingAdapter()

    with pytest.raises(SendBypassError):
        await dispatch_email(
            cast(SendPermit, SendRefused(_decision(allowed=False))),
            _message(),
            cast(EmailAdapterPort, adapter),
        )

    assert adapter.sent == []


async def test_dispatch_rejects_a_mismatched_operation_key() -> None:
    gate = _FixedGate(decision=_decision(allowed=True))
    authorization = await authorize_send(_session(), _request(), gate=gate)
    assert isinstance(authorization, SendPermit)
    adapter = _RecordingAdapter()

    with pytest.raises(SendBypassError):
        await dispatch_email(
            authorization,
            _message(operation_key="email:other:run:step:1"),
            cast(EmailAdapterPort, adapter),
        )

    assert adapter.sent == []


async def test_dispatch_rejects_a_mismatched_recipient() -> None:
    gate = _FixedGate(decision=_decision(allowed=True))
    authorization = await authorize_send(_session(), _request(), gate=gate)
    assert isinstance(authorization, SendPermit)
    adapter = _RecordingAdapter()

    with pytest.raises(SendBypassError):
        await dispatch_email(
            authorization,
            _message(recipient="someone-else@example.invalid"),
            cast(EmailAdapterPort, adapter),
        )

    assert adapter.sent == []


async def test_authorized_send_reaches_the_adapter_once() -> None:
    gate = _FixedGate(decision=_decision(allowed=True))
    authorization = await authorize_send(_session(), _request(), gate=gate)
    assert isinstance(authorization, SendPermit)
    adapter = _RecordingAdapter()

    result = await dispatch_email(
        authorization,
        _message(recipient=RECIPIENT.lower()),
        cast(EmailAdapterPort, adapter),
    )

    assert result.provider_message_id == "synthetic-message-id"
    assert [sent.operation_key for sent in adapter.sent] == [OPERATION_KEY]
    assert len(gate.calls) == 1


async def test_refused_send_returns_the_gate_decision() -> None:
    gate = _FixedGate(decision=_decision(allowed=False))

    authorization = await authorize_send(_session(), _request(), gate=gate)

    assert isinstance(authorization, SendRefused)
    assert authorization.decision.allowed is False
    assert authorization.decision.blockers


async def test_authorize_rejects_an_allowed_decision_without_an_operation_key() -> None:
    with pytest.raises(SendEntryError):
        await authorize_send(
            _session(),
            _request(operation_key=None),
            gate=_FixedGate(_decision(allowed=True)),
        )
