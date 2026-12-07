"""Table-driven tests for the pure communication policy engine (CF-060).

The engine never touches a database or the wall clock, so every combination
can be enumerated here. The acceptance rule is absolute: unknown marketing
eligibility never sends. Any change to "default allow" breaks the tests below.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

import pytest
from pydantic import ValidationError

from backend.communication.models import (
    CommunicationChannel,
    EvidenceStatus,
    MessagePurpose,
)
from backend.communication.policy import (
    EvidenceSnapshot,
    JurisdictionRule,
    PolicyVersionRef,
    ReasonCode,
    RecipientContext,
    RecipientType,
    SendPermissionRequest,
    canonical_rules_hash,
    evaluate_send_permission,
)

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
POLICY = PolicyVersionRef(
    policy_version="2026.12.1",
    rules_hash="a" * 64,
    effective_from=datetime(2026, 12, 1, tzinfo=UTC),
)


def _rule(**overrides: Any) -> JurisdictionRule:
    values: dict[str, Any] = {
        "rule_id": "de-email-marketing",
        "jurisdiction": "DE",
        "channel": CommunicationChannel.EMAIL,
        "message_purpose": MessagePurpose.MARKETING,
        "allowed": True,
        "allowed_start_local_time": time(8, 0),
        "allowed_end_local_time": time(18, 0),
        "timezone_name": "Europe/Berlin",
        "local_utc_offset_minutes": 60,
        "frequency_limit_per_window": 2,
        "frequency_window_hours": 24,
        "basis_note": "Recorded consent on file.",
    }
    values.update(overrides)
    return JurisdictionRule(**values)


def _evidence(**overrides: Any) -> EvidenceSnapshot:
    values: dict[str, Any] = {
        "status": EvidenceStatus.GRANTED,
        "channel": CommunicationChannel.EMAIL,
        "message_purpose": MessagePurpose.MARKETING,
        "captured_at": datetime(2026, 12, 1, tzinfo=UTC),
        "evidence_ref": "consent-record:1",
        "policy_version": "2026.12.1",
    }
    values.update(overrides)
    return EvidenceSnapshot(**values)


def _request(**overrides: Any) -> SendPermissionRequest:
    values: dict[str, Any] = {
        "purpose": MessagePurpose.MARKETING,
        "channel": CommunicationChannel.EMAIL,
        "recipient": RecipientContext(
            jurisdiction="DE",
            recipient_type=RecipientType.CONSUMER,
        ),
        "now": NOW,
        "evidence": (_evidence(),),
        "policy_version": POLICY,
        "jurisdiction_rules": (_rule(),),
        "sent_count_in_window": 0,
    }
    values.update(overrides)
    return SendPermissionRequest(**values)


@pytest.mark.parametrize(
    ("case", "overrides", "expected_reason"),
    [
        (
            "evidence missing",
            {"evidence": ()},
            ReasonCode.EVIDENCE_MISSING,
        ),
        (
            "evidence unknown",
            {"evidence": (_evidence(status=EvidenceStatus.UNKNOWN),)},
            ReasonCode.EVIDENCE_UNKNOWN,
        ),
        (
            "evidence revoked",
            {"evidence": (_evidence(status=EvidenceStatus.REVOKED),)},
            ReasonCode.EVIDENCE_REVOKED,
        ),
        (
            "jurisdiction unknown",
            {
                "recipient": RecipientContext(
                    jurisdiction=None,
                    recipient_type=RecipientType.CONSUMER,
                )
            },
            ReasonCode.JURISDICTION_UNKNOWN,
        ),
        (
            "recipient type unknown",
            {
                "recipient": RecipientContext(
                    jurisdiction="DE",
                    recipient_type=RecipientType.UNKNOWN,
                )
            },
            ReasonCode.RECIPIENT_TYPE_UNKNOWN,
        ),
        (
            "outside allowed window",
            {"now": datetime(2026, 12, 7, 20, 0, tzinfo=UTC)},
            ReasonCode.OUTSIDE_ALLOWED_WINDOW,
        ),
        (
            "frequency limit exceeded",
            {"sent_count_in_window": 2},
            ReasonCode.FREQUENCY_LIMIT_EXCEEDED,
        ),
        (
            "jurisdiction rule missing",
            {
                "recipient": RecipientContext(
                    jurisdiction="FR",
                    recipient_type=RecipientType.CONSUMER,
                )
            },
            ReasonCode.JURISDICTION_RULE_MISSING,
        ),
        (
            "jurisdiction disallows",
            {"jurisdiction_rules": (_rule(allowed=False),)},
            ReasonCode.JURISDICTION_NOT_ALLOWED,
        ),
        (
            "transactional not in send path",
            {"purpose": MessagePurpose.TRANSACTIONAL},
            ReasonCode.PURPOSE_NOT_IN_SEND_PATH,
        ),
        (
            "policy not yet effective",
            {
                "policy_version": PolicyVersionRef(
                    policy_version="2026.12.2",
                    rules_hash="b" * 64,
                    effective_from=datetime(2027, 1, 1, tzinfo=UTC),
                )
            },
            ReasonCode.POLICY_NOT_EFFECTIVE,
        ),
    ],
)
def test_blocking_cases_return_reason_code(
    case: str,
    overrides: dict[str, Any],
    expected_reason: ReasonCode,
) -> None:
    decision = evaluate_send_permission(_request(**overrides))

    assert decision.allowed is False, case
    assert expected_reason in decision.reasons, case


def test_all_conditions_satisfied_allows_send() -> None:
    decision = evaluate_send_permission(_request())

    assert decision.allowed is True
    assert decision.reasons == ()
    assert decision.policy_version == "2026.12.1"
    assert decision.matched_rule_id == "de-email-marketing"


def test_unknown_marketing_eligibility_blocks_send() -> None:
    """Acceptance criterion: unknown marketing eligibility never sends.

    A mutation that made the engine default to allow would flip ``allowed`` to
    true here and fail the assertion.
    """

    for evidence in (
        (),
        (_evidence(status=EvidenceStatus.UNKNOWN),),
        (_evidence(status=EvidenceStatus.REVOKED),),
    ):
        decision = evaluate_send_permission(_request(evidence=evidence))
        assert decision.allowed is False
        assert decision.reasons


def test_latest_evidence_wins_regardless_of_input_order() -> None:
    revoked = _evidence(
        status=EvidenceStatus.REVOKED,
        captured_at=datetime(2026, 12, 5, tzinfo=UTC),
        evidence_ref="revocation:2",
    )
    older_grant = _evidence(
        status=EvidenceStatus.GRANTED,
        captured_at=datetime(2026, 12, 1, tzinfo=UTC),
    )

    for ordering in ((revoked, older_grant), (older_grant, revoked)):
        decision = evaluate_send_permission(_request(evidence=ordering))
        assert decision.allowed is False
        assert ReasonCode.EVIDENCE_REVOKED in decision.reasons


def test_evidence_for_other_purpose_or_channel_is_ignored() -> None:
    other_purpose = _evidence(message_purpose=MessagePurpose.TRANSACTIONAL)

    decision = evaluate_send_permission(_request(evidence=(other_purpose,)))

    assert decision.allowed is False
    assert ReasonCode.EVIDENCE_MISSING in decision.reasons


def test_overnight_window_wraps_across_midnight() -> None:
    overnight = _rule(
        allowed_start_local_time=time(20, 0),
        allowed_end_local_time=time(6, 0),
        local_utc_offset_minutes=0,
    )

    during = evaluate_send_permission(
        _request(
            jurisdiction_rules=(overnight,),
            now=datetime(2026, 12, 7, 23, 0, tzinfo=UTC),
        )
    )
    outside = evaluate_send_permission(
        _request(
            jurisdiction_rules=(overnight,),
            now=datetime(2026, 12, 7, 12, 0, tzinfo=UTC),
        )
    )

    assert during.allowed is True
    assert outside.allowed is False
    assert ReasonCode.OUTSIDE_ALLOWED_WINDOW in outside.reasons


def test_equal_window_bounds_mean_all_day() -> None:
    all_day = _rule(
        allowed_start_local_time=time(0, 0),
        allowed_end_local_time=time(0, 0),
    )

    decision = evaluate_send_permission(
        _request(
            jurisdiction_rules=(all_day,),
            now=datetime(2026, 12, 7, 3, 0, tzinfo=UTC),
        )
    )

    assert decision.allowed is True


def test_frequency_limit_zero_blocks_every_send() -> None:
    decision = evaluate_send_permission(
        _request(jurisdiction_rules=(_rule(frequency_limit_per_window=0),))
    )

    assert decision.allowed is False
    assert ReasonCode.FREQUENCY_LIMIT_EXCEEDED in decision.reasons


def test_duplicate_rule_scope_is_rejected_before_evaluation() -> None:
    with pytest.raises(ValidationError):
        _request(jurisdiction_rules=(_rule(), _rule(rule_id="de-email-marketing-2")))


def test_partial_window_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _rule(allowed_end_local_time=None)


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _request(now=datetime(2026, 12, 7, 10, 0))


def test_utc_offset_outside_supported_range_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _rule(local_utc_offset_minutes=900)


def test_canonical_hash_is_order_independent() -> None:
    first = _rule(rule_id="a")
    second = _rule(rule_id="b", jurisdiction="FR")

    assert canonical_rules_hash((first, second)) == canonical_rules_hash((second, first))


def test_canonical_hash_changes_when_a_rule_changes() -> None:
    baseline = canonical_rules_hash((_rule(),))
    changed = canonical_rules_hash((_rule(frequency_limit_per_window=3),))

    assert baseline != changed
    assert len(baseline) == 64
