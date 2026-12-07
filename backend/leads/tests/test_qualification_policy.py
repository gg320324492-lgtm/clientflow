"""Deterministic qualification policy tests (CF-052).

Every rule has a positive and a negative case, conflicts are resolved by the
declared priority, missing and low-confidence data is never treated as
satisfied, and a decision is reproducible across repeated runs, serialization
round-trips and rule declaration order.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from backend.leads.qualification import (
    EXTRACTION_SCHEMA_V1,
    LeadExtractionV1,
    validate_extraction_payload,
)
from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.policy import (
    DEFAULT_QUALIFICATION_POLICY,
    QUALIFICATION_POLICY_V1,
    AllOfCondition,
    AlwaysCondition,
    Condition,
    ConditionResult,
    FieldAbsentCondition,
    FieldMissingOrUncertainCondition,
    FieldPresentCondition,
    FindingBasis,
    KeyNeedsContainAnyCondition,
    NotCondition,
    OverallConfidenceBelowCondition,
    QualificationOutcome,
    QualificationPolicy,
    QualificationRule,
    RuleField,
    TextContainsAnyCondition,
    UnknownQualificationPolicyError,
    evaluate_condition,
    evaluate_qualification,
    extraction_fingerprint,
    resolve_policy,
)

_NULL = {"value": None, "confidence": None}


def _extraction(**overrides: object) -> LeadExtractionV1:
    return validate_extraction_payload(
        synthetic_extraction_payload(**overrides),
        schema_version=EXTRACTION_SCHEMA_V1,
    )


def _rule(
    rule_id: str,
    priority: int,
    condition: Condition,
    *,
    outcome: QualificationOutcome = QualificationOutcome.QUALIFIED,
    insufficient_data_outcome: QualificationOutcome | None = None,
) -> QualificationRule:
    return QualificationRule(
        rule_id=rule_id,
        description=f"test rule {rule_id}",
        priority=priority,
        condition=condition,
        outcome=outcome,
        insufficient_data_outcome=insufficient_data_outcome,
    )


def _policy(*rules: QualificationRule) -> QualificationPolicy:
    return QualificationPolicy(
        policy_version=QUALIFICATION_POLICY_V1,
        description="test policy",
        rules=rules,
    )


def _fallback(
    priority: int = 0, outcome: QualificationOutcome = QualificationOutcome.NEEDS_REVIEW
) -> QualificationRule:
    return _rule("fallback_rule", priority, AlwaysCondition(), outcome=outcome)


# ---------------------------------------------------------------------------
# Default policy: one positive and one negative case per rule
# ---------------------------------------------------------------------------


def test_qualified_demo_rule_matches_a_demo_request() -> None:
    decision = evaluate_qualification(_extraction())

    assert decision.outcome is QualificationOutcome.QUALIFIED
    assert decision.deciding_rule_id == "qualified_demo_or_pricing_request"
    finding = decision.findings[0]
    assert finding.priority == 60
    assert finding.basis is FindingBasis.CONDITION_MATCHED


def test_qualified_demo_rule_does_not_match_a_generic_request() -> None:
    extraction = _extraction(
        intent={"value": "Looking around", "confidence": 0.80},
        key_needs=["exploring options"],
        timeline=_NULL,
    )

    assert (
        evaluate_condition(
            TextContainsAnyCondition(
                field=RuleField.INTENT,
                keywords=("demo", "pricing", "quote"),
                min_confidence=0.60,
            ),
            extraction,
        )
        is ConditionResult.NOT_MATCHED
    )
    assert (
        evaluate_condition(
            KeyNeedsContainAnyCondition(keywords=("demo", "pricing", "quote")),
            extraction,
        )
        is ConditionResult.NOT_MATCHED
    )


def test_negative_intent_rule_sets_not_qualified() -> None:
    decision = evaluate_qualification(
        _extraction(intent={"value": "Please unsubscribe me", "confidence": 0.93})
    )

    assert decision.outcome is QualificationOutcome.NOT_QUALIFIED
    assert decision.deciding_rule_id == "not_qualified_negative_intent"


def test_timeline_rule_qualifies_intent_with_a_trusted_timeline() -> None:
    extraction = _extraction(
        intent={"value": "Interested in the platform", "confidence": 0.80},
        key_needs=["platform access"],
        timeline={"value": "next month", "confidence": 0.75},
    )

    decision = evaluate_qualification(extraction)

    assert decision.outcome is QualificationOutcome.QUALIFIED
    assert decision.deciding_rule_id == "qualified_intent_with_timeline"
    assert "qualified_demo_or_pricing_request" not in {
        finding.rule_id for finding in decision.findings
    }


def test_timeline_rule_does_not_match_without_a_timeline() -> None:
    condition = AllOfCondition(
        conditions=(
            FieldPresentCondition(field=RuleField.INTENT, min_confidence=0.60),
            FieldPresentCondition(field=RuleField.TIMELINE, min_confidence=0.60),
        )
    )
    extraction = _extraction(
        intent={"value": "Interested in the platform", "confidence": 0.80},
        key_needs=["platform access"],
        timeline=_NULL,
    )

    assert evaluate_condition(condition, extraction) is ConditionResult.NOT_MATCHED


def test_low_overall_confidence_rule_forces_review() -> None:
    decision = evaluate_qualification(_extraction(confidence=0.30))

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.deciding_rule_id == "review_low_overall_confidence"


def test_low_overall_confidence_rule_does_not_match_when_confident() -> None:
    decision = evaluate_qualification(_extraction(confidence=0.85))

    assert decision.deciding_rule_id != "review_low_overall_confidence"


def test_missing_intent_rule_forces_review() -> None:
    decision = evaluate_qualification(_extraction(intent=_NULL))

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.deciding_rule_id == "review_missing_or_uncertain_intent"


def test_missing_intent_rule_does_not_match_a_trusted_intent() -> None:
    extraction = _extraction()
    condition = FieldMissingOrUncertainCondition(field=RuleField.INTENT, min_confidence=0.60)

    assert evaluate_condition(condition, extraction) is ConditionResult.NOT_MATCHED


def test_missing_company_rule_forces_review() -> None:
    decision = evaluate_qualification(_extraction(company=_NULL))

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.deciding_rule_id == "review_missing_or_uncertain_company"


def test_missing_company_rule_does_not_match_a_trusted_company() -> None:
    extraction = _extraction()
    condition = FieldMissingOrUncertainCondition(field=RuleField.COMPANY, min_confidence=0.60)

    assert evaluate_condition(condition, extraction) is ConditionResult.NOT_MATCHED


# ---------------------------------------------------------------------------
# Conflict handling and priority
# ---------------------------------------------------------------------------


def test_highest_priority_finding_decides_and_all_matches_are_recorded() -> None:
    # The demo rule (60) and the timeline rule (50) still match, but the
    # low-confidence review rule (100) must decide.
    decision = evaluate_qualification(_extraction(confidence=0.30))

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.deciding_rule_id == "review_low_overall_confidence"
    assert [finding.rule_id for finding in decision.findings] == [
        "review_low_overall_confidence",
        "qualified_demo_or_pricing_request",
        "qualified_intent_with_timeline",
        "review_no_rule_matched",
    ]
    assert decision.findings[0].priority > decision.findings[1].priority


def test_review_priority_beats_qualified_when_intent_is_missing() -> None:
    decision = evaluate_qualification(_extraction(intent=_NULL))

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.deciding_rule_id == "review_missing_or_uncertain_intent"
    # The demo rule still fired from key_needs, but lost on priority.
    assert "qualified_demo_or_pricing_request" in {finding.rule_id for finding in decision.findings}


def test_rule_declaration_order_does_not_change_the_decision() -> None:
    reversed_policy = QualificationPolicy(
        policy_version=DEFAULT_QUALIFICATION_POLICY.policy_version,
        description=DEFAULT_QUALIFICATION_POLICY.description,
        rules=tuple(reversed(DEFAULT_QUALIFICATION_POLICY.rules)),
    )

    forward = evaluate_qualification(_extraction())
    backward = evaluate_qualification(_extraction(), policy=reversed_policy)

    assert forward.model_dump() == backward.model_dump()
    assert forward.decision_fingerprint == backward.decision_fingerprint


def test_every_decision_is_backed_by_a_recorded_rule() -> None:
    extractions = [
        _extraction(),
        _extraction(confidence=0.20),
        _extraction(intent=_NULL),
        _extraction(intent={"value": "Please unsubscribe me", "confidence": 0.90}),
        _extraction(
            intent={"value": "Just browsing", "confidence": 0.80},
            key_needs=[],
            timeline=_NULL,
        ),
    ]

    for extraction in extractions:
        decision = evaluate_qualification(extraction)
        assert decision.deciding_rule_id in {f.rule_id for f in decision.findings}
        assert decision.outcome is decision.findings[0].outcome


# ---------------------------------------------------------------------------
# Missing and low-confidence data
# ---------------------------------------------------------------------------


def test_insufficient_data_outcome_is_explicit_and_recorded() -> None:
    policy = _policy(
        _rule(
            "demo_intent",
            10,
            TextContainsAnyCondition(
                field=RuleField.INTENT,
                keywords=("demo",),
                min_confidence=0.60,
            ),
            outcome=QualificationOutcome.QUALIFIED,
            insufficient_data_outcome=QualificationOutcome.NEEDS_REVIEW,
        ),
        _fallback(),
    )

    decision = evaluate_qualification(
        _extraction(intent={"value": "Asked for a demo", "confidence": 0.20}),
        policy=policy,
    )

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    finding = decision.findings[0]
    assert finding.rule_id == "demo_intent"
    assert finding.basis is FindingBasis.INSUFFICIENT_DATA
    assert finding.condition_result is ConditionResult.INSUFFICIENT_DATA


def test_insufficient_data_is_ignored_only_when_rule_declares_none() -> None:
    policy = _policy(
        _rule(
            "demo_intent",
            10,
            TextContainsAnyCondition(
                field=RuleField.INTENT,
                keywords=("demo",),
                min_confidence=0.60,
            ),
            insufficient_data_outcome=None,
        ),
        _fallback(),
    )

    decision = evaluate_qualification(
        _extraction(intent={"value": "Asked for a demo", "confidence": 0.20}),
        policy=policy,
    )

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.deciding_rule_id == "fallback_rule"
    assert [f.rule_id for f in decision.findings] == ["fallback_rule"]


def test_not_matched_rule_does_not_fire() -> None:
    policy = _policy(
        _rule(
            "demo_intent",
            10,
            TextContainsAnyCondition(
                field=RuleField.INTENT,
                keywords=("demo",),
                min_confidence=0.60,
            ),
            outcome=QualificationOutcome.QUALIFIED,
            insufficient_data_outcome=QualificationOutcome.QUALIFIED,
        ),
        _fallback(),
    )

    decision = evaluate_qualification(
        _extraction(intent={"value": "Pricing question", "confidence": 0.90}),
        policy=policy,
    )

    assert decision.deciding_rule_id == "fallback_rule"
    assert decision.findings[0].basis is FindingBasis.CONDITION_MATCHED


def test_value_without_confidence_is_insufficient_data() -> None:
    extraction = _extraction(intent={"value": "Asked for a demo", "confidence": None})
    condition = FieldPresentCondition(field=RuleField.INTENT, min_confidence=0.0)

    assert evaluate_condition(condition, extraction) is ConditionResult.INSUFFICIENT_DATA


def test_empty_key_needs_is_insufficient_data() -> None:
    policy = _policy(
        _rule(
            "pricing_need",
            10,
            KeyNeedsContainAnyCondition(keywords=("pricing",)),
            outcome=QualificationOutcome.QUALIFIED,
            insufficient_data_outcome=QualificationOutcome.NEEDS_REVIEW,
        ),
        _fallback(),
    )

    decision = evaluate_qualification(_extraction(key_needs=[]), policy=policy)

    assert decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert decision.findings[0].basis is FindingBasis.INSUFFICIENT_DATA


def test_field_absent_condition_distinguishes_absent_from_uncertain() -> None:
    condition = FieldAbsentCondition(field=RuleField.TIMELINE, min_confidence=0.60)

    assert evaluate_condition(condition, _extraction(timeline=_NULL)) is ConditionResult.MATCHED
    assert evaluate_condition(condition, _extraction()) is ConditionResult.NOT_MATCHED
    assert (
        evaluate_condition(
            condition,
            _extraction(timeline={"value": "Q1", "confidence": 0.10}),
        )
        is ConditionResult.INSUFFICIENT_DATA
    )


def test_not_condition_propagates_insufficient_data() -> None:
    condition = NotCondition(
        condition=FieldPresentCondition(field=RuleField.BUDGET_SIGNAL, min_confidence=0.60)
    )

    assert evaluate_condition(condition, _extraction()) is ConditionResult.MATCHED
    assert (
        evaluate_condition(
            condition,
            _extraction(budget_signal={"value": "10k", "confidence": 0.10}),
        )
        is ConditionResult.INSUFFICIENT_DATA
    )


def test_overall_confidence_threshold_is_strict() -> None:
    condition = OverallConfidenceBelowCondition(threshold=0.50)

    assert (
        evaluate_condition(condition, _extraction(confidence=0.50)) is ConditionResult.NOT_MATCHED
    )
    assert evaluate_condition(condition, _extraction(confidence=0.49)) is ConditionResult.MATCHED


# ---------------------------------------------------------------------------
# Policy validation
# ---------------------------------------------------------------------------


def _replace_rule(
    policy: QualificationPolicy, target_rule_id: str, **changes: object
) -> QualificationPolicy:
    rules = tuple(
        rule.model_copy(update=changes) if rule.rule_id == target_rule_id else rule
        for rule in policy.rules
    )
    return QualificationPolicy(
        policy_version=policy.policy_version,
        description=policy.description,
        rules=rules,
    )


def test_duplicate_priorities_are_rejected() -> None:
    with pytest.raises(ValidationError, match="priorities must be unique"):
        _replace_rule(
            DEFAULT_QUALIFICATION_POLICY,
            "review_no_rule_matched",
            priority=60,
        )


def test_duplicate_rule_ids_are_rejected() -> None:
    with pytest.raises(ValidationError, match="rule ids must be unique"):
        _replace_rule(
            DEFAULT_QUALIFICATION_POLICY,
            "qualified_intent_with_timeline",
            rule_id="qualified_demo_or_pricing_request",
        )


def test_policy_without_fallback_is_rejected() -> None:
    rules = tuple(
        rule
        for rule in DEFAULT_QUALIFICATION_POLICY.rules
        if rule.rule_id != "review_no_rule_matched"
    )
    with pytest.raises(ValidationError, match="exactly one unconditional fallback"):
        QualificationPolicy(
            policy_version=QUALIFICATION_POLICY_V1,
            description="no fallback",
            rules=rules,
        )


def test_fallback_must_have_the_lowest_priority() -> None:
    with pytest.raises(ValidationError, match="fallback rule must have the lowest"):
        _replace_rule(
            DEFAULT_QUALIFICATION_POLICY,
            "review_no_rule_matched",
            priority=10_000,
        )


def test_empty_rule_set_is_rejected() -> None:
    with pytest.raises(ValidationError):
        QualificationPolicy(
            policy_version=QUALIFICATION_POLICY_V1,
            description="empty",
            rules=(),
        )


def test_unknown_rule_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        QualificationRule.model_validate(
            {
                "rule_id": "bad_rule",
                "description": "unknown condition key",
                "priority": 10,
                "condition": {
                    "kind": "field_present",
                    "field": "intent",
                    "min_confidence": 0.5,
                    "unexpected": True,
                },
                "outcome": "qualified",
                "insufficient_data_outcome": None,
            }
        )


def test_rule_field_enum_covers_every_scalar_extraction_field() -> None:
    scalar_fields = set(LeadExtractionV1.model_fields) - {
        "schema_version",
        "key_needs",
        "confidence",
    }

    assert {field.value for field in RuleField} == scalar_fields


# ---------------------------------------------------------------------------
# Determinism, versioning and replay
# ---------------------------------------------------------------------------


def test_repeated_runs_produce_identical_decisions() -> None:
    extraction = _extraction()
    payloads = {evaluate_qualification(extraction).model_dump_json() for _ in range(10)}

    assert len(payloads) == 1


def test_fingerprints_are_stable_and_input_addressed() -> None:
    extraction = _extraction()
    first = evaluate_qualification(extraction)
    second = evaluate_qualification(extraction)

    assert first.input_fingerprint == extraction_fingerprint(extraction)
    assert first.decision_fingerprint == second.decision_fingerprint
    assert first.input_fingerprint != extraction_fingerprint(_extraction(confidence=0.9))

    other = evaluate_qualification(_extraction(confidence=0.9))
    assert other.decision_fingerprint != first.decision_fingerprint


def test_policy_json_round_trip_replays_the_same_decision() -> None:
    extraction = _extraction()
    serialized = DEFAULT_QUALIFICATION_POLICY.model_dump_json()
    restored = QualificationPolicy.model_validate_json(serialized)

    assert restored == DEFAULT_QUALIFICATION_POLICY
    assert (
        evaluate_qualification(extraction, policy=restored).decision_fingerprint
        == evaluate_qualification(extraction).decision_fingerprint
    )


def test_decision_serializes_to_a_json_audit_payload() -> None:
    decision = evaluate_qualification(_extraction())
    payload = decision.as_audit_payload()

    assert json.loads(json.dumps(payload)) == payload
    assert payload["policy_version"] == QUALIFICATION_POLICY_V1
    assert payload["outcome"] == "qualified"
    assert isinstance(payload["findings"], list)


def test_policy_version_change_changes_behaviour() -> None:
    v2_rules = tuple(
        QualificationRule(
            rule_id=rule.rule_id,
            description=rule.description,
            priority=rule.priority,
            condition=OverallConfidenceBelowCondition(threshold=0.95),
            outcome=rule.outcome,
            insufficient_data_outcome=rule.insufficient_data_outcome,
        )
        if rule.rule_id == "review_low_overall_confidence"
        else rule
        for rule in DEFAULT_QUALIFICATION_POLICY.rules
    )
    policy_v2 = QualificationPolicy(
        policy_version="qualification_policy.v2",
        description="v2 raises the low-confidence review threshold",
        rules=v2_rules,
    )

    extraction = _extraction()  # overall confidence 0.85
    v1_decision = evaluate_qualification(extraction)
    v2_decision = evaluate_qualification(extraction, policy=policy_v2)

    assert v1_decision.outcome is QualificationOutcome.QUALIFIED
    assert v2_decision.outcome is QualificationOutcome.NEEDS_REVIEW
    assert v2_decision.policy_version == "qualification_policy.v2"
    assert v1_decision.decision_fingerprint != v2_decision.decision_fingerprint


def test_registered_policy_can_be_resolved_by_version() -> None:
    assert resolve_policy(QUALIFICATION_POLICY_V1) is DEFAULT_QUALIFICATION_POLICY


def test_unknown_policy_version_is_rejected() -> None:
    with pytest.raises(UnknownQualificationPolicyError, match="unknown"):
        resolve_policy("qualification_policy.v999")
