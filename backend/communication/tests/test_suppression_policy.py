"""Exhaustive unit tests for the pure suppression decision (CF-061)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from backend.communication.models import (
    CommunicationChannel,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.suppression import (
    SuppressionDecision,
    SuppressionGate,
    SuppressionRecord,
    evaluate_suppression,
    normalize_recipient_identifier,
)

RECIPIENT = "person@example.test"
CHANNEL = CommunicationChannel.EMAIL
EARLY = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
LATE = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


def _record(
    *,
    captured_at: datetime = LATE,
    recipient_identifier: str = RECIPIENT,
    channel: CommunicationChannel = CHANNEL,
    reason: SuppressionReason = SuppressionReason.UNSUBSCRIBED,
    source: EvidenceSource = EvidenceSource.USER,
) -> SuppressionRecord:
    return SuppressionRecord(
        suppression_id=uuid4(),
        recipient_identifier=recipient_identifier,
        channel=channel,
        reason=reason,
        source=source,
        captured_at=captured_at,
    )


def test_normalize_identifier_trims_and_case_folds() -> None:
    assert normalize_recipient_identifier("  Person@Example.TEST ") == RECIPIENT


@pytest.mark.parametrize("value", ["", "   "])
def test_normalize_identifier_rejects_empty(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_recipient_identifier(value)


def test_no_record_means_not_suppressed() -> None:
    decision = evaluate_suppression((), recipient_identifier=RECIPIENT, channel=CHANNEL)

    assert decision.suppressed is False
    assert decision.reason is None
    assert decision.suppression_id is None


def test_matching_record_suppresses() -> None:
    record = _record(reason=SuppressionReason.HARD_BOUNCED, source=EvidenceSource.PROVIDER)

    decision = evaluate_suppression((record,), recipient_identifier=RECIPIENT, channel=CHANNEL)

    assert decision.suppressed is True
    assert decision.reason is SuppressionReason.HARD_BOUNCED
    assert decision.source is EvidenceSource.PROVIDER
    assert decision.captured_at == record.captured_at
    assert decision.suppression_id == record.suppression_id


def test_recipient_comparison_is_normalized() -> None:
    record = _record(recipient_identifier="  PERSON@EXAMPLE.TEST ")

    decision = evaluate_suppression((record,), recipient_identifier=RECIPIENT, channel=CHANNEL)

    assert decision.suppressed is True


def test_other_recipient_does_not_suppress() -> None:
    record = _record(recipient_identifier="other@example.test")

    decision = evaluate_suppression((record,), recipient_identifier=RECIPIENT, channel=CHANNEL)

    assert decision.suppressed is False


def test_latest_record_wins_and_history_is_ignored() -> None:
    older = _record(captured_at=EARLY, reason=SuppressionReason.MANUAL)
    newer = _record(captured_at=LATE, reason=SuppressionReason.COMPLAINED)

    decision = evaluate_suppression(
        (older, newer),
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
    )

    assert decision.suppressed is True
    assert decision.reason is SuppressionReason.COMPLAINED
    assert decision.suppression_id == newer.suppression_id


def test_order_of_input_does_not_matter() -> None:
    older = _record(captured_at=EARLY, reason=SuppressionReason.MANUAL)
    newer = _record(captured_at=LATE, reason=SuppressionReason.COMPLAINED)

    forward = evaluate_suppression((older, newer), recipient_identifier=RECIPIENT, channel=CHANNEL)
    backward = evaluate_suppression((newer, older), recipient_identifier=RECIPIENT, channel=CHANNEL)

    assert forward == backward


def test_as_of_hides_future_records() -> None:
    record = _record(captured_at=LATE)

    decision = evaluate_suppression(
        (record,),
        recipient_identifier=RECIPIENT,
        channel=CHANNEL,
        as_of=EARLY,
    )

    assert decision.suppressed is False


@pytest.mark.parametrize(
    ("suppressed", "policy_allowed", "expected"),
    [
        (False, True, True),
        (True, True, False),
        (False, False, False),
        (True, False, False),
    ],
)
def test_suppression_and_policy_are_independent_gates(
    suppressed: bool,
    policy_allowed: bool,
    expected: bool,
) -> None:
    decision = SuppressionDecision(
        suppressed=suppressed,
        reason=SuppressionReason.UNSUBSCRIBED if suppressed else None,
    )

    gate = SuppressionGate(suppression=decision, policy_allowed=policy_allowed)

    assert gate.allowed is expected


def test_decision_does_not_expose_recipient_identifier() -> None:
    assert "recipient_identifier" not in SuppressionDecision.model_fields
