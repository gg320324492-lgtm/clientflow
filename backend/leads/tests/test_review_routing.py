"""Deterministic confidence / human-review routing tests (CF-053).

The routing function is pure, so these tests need no database. They cover the
three routes, the exact threshold boundary (equal passes, below forces
review), missing confidence and missing critical data, qualification
``needs_review``, conflicting findings and policy validation.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from backend.leads.qualification import (
    DEFAULT_QUALIFICATION_POLICY,
    EXTRACTION_SCHEMA_V1,
    AlwaysCondition,
    FieldConfidenceThreshold,
    FieldPresentCondition,
    LeadExtractionV1,
    OutcomeRoute,
    QualificationDecision,
    QualificationOutcome,
    QualificationPolicy,
    QualificationRule,
    RoutingDecision,
    RoutingInputError,
    RoutingOutcome,
    RoutingPolicy,
    RoutingReasonCode,
    RuleField,
    UnknownRoutingPolicyError,
    evaluate_qualification,
    resolve_routing_policy,
    route_lead,
    validate_extraction_payload,
)
from backend.leads.qualification.mock import synthetic_extraction_payload

_ROUTES = (
    OutcomeRoute(
        qualification_outcome=QualificationOutcome.QUALIFIED,
        routing_outcome=RoutingOutcome.AUTO_QUALIFIED,
    ),
    OutcomeRoute(
        qualification_outcome=QualificationOutcome.NOT_QUALIFIED,
        routing_outcome=RoutingOutcome.AUTO_REJECTED,
    ),
)


def _extraction(**overrides: object) -> LeadExtractionV1:
    return validate_extraction_payload(
        synthetic_extraction_payload(**overrides),
        schema_version=EXTRACTION_SCHEMA_V1,
    )


def _decision(extraction: LeadExtractionV1) -> QualificationDecision:
    return evaluate_qualification(extraction, policy=DEFAULT_QUALIFICATION_POLICY)


def _routing_policy(**overrides: object) -> RoutingPolicy:
    values: dict[str, object] = {
        "routing_version": "lead_routing.v1",
        "field_thresholds": (
            FieldConfidenceThreshold(field=RuleField.COMPANY, min_confidence=0.60),
        ),
        "overall_confidence_threshold": 0.60,
        "outcome_routes": _ROUTES,
    }
    values.update(overrides)
    return RoutingPolicy(**values)


def _reason_codes(decision: RoutingDecision) -> set[RoutingReasonCode]:
    return {reason.code for reason in decision.reasons}


def test_clean_qualified_lead_routes_automatically() -> None:
    extraction = _extraction()
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.QUALIFIED

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.AUTO_QUALIFIED
    assert routing.qualification_outcome is QualificationOutcome.QUALIFIED
    assert routing.qualification_policy_version == qualification.policy_version
    assert _reason_codes(routing) == {RoutingReasonCode.QUALIFICATION_MAPPED}


def test_decided_not_qualified_lead_routes_automatically() -> None:
    extraction = _extraction(
        intent={"value": "not interested, please unsubscribe", "confidence": 0.95},
        key_needs=[],
        timeline={"value": None, "confidence": None},
    )
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.NOT_QUALIFIED

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.AUTO_REJECTED
    assert _reason_codes(routing) == {RoutingReasonCode.QUALIFICATION_MAPPED}


def test_qualification_needs_review_always_routes_to_review() -> None:
    extraction = _extraction(
        intent={"value": "hello there", "confidence": 0.95},
        key_needs=[],
        timeline={"value": None, "confidence": None},
    )
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.NEEDS_REVIEW

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.NEEDS_REVIEW
    assert RoutingReasonCode.QUALIFICATION_NEEDS_REVIEW in _reason_codes(routing)


def test_field_confidence_equal_to_threshold_passes() -> None:
    extraction = _extraction(contact_name={"value": "Synthetic Contact", "confidence": 0.60})
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.QUALIFIED

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.AUTO_QUALIFIED
    assert RoutingReasonCode.LOW_CONFIDENCE_FIELD not in _reason_codes(routing)


def test_field_confidence_below_threshold_forces_review() -> None:
    extraction = _extraction(contact_name={"value": "Synthetic Contact", "confidence": 0.5999})
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.QUALIFIED

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.NEEDS_REVIEW
    low = [
        reason
        for reason in routing.reasons
        if reason.code is RoutingReasonCode.LOW_CONFIDENCE_FIELD
    ]
    assert len(low) == 1
    assert low[0].field is RuleField.CONTACT_NAME
    assert low[0].confidence == pytest.approx(0.5999)
    assert low[0].threshold == pytest.approx(0.60)


def test_overall_confidence_equal_to_threshold_passes() -> None:
    extraction = _extraction(confidence=0.85)
    qualification = _decision(extraction)

    routing = route_lead(
        extraction,
        qualification,
        policy=_routing_policy(overall_confidence_threshold=0.85),
    )

    assert routing.outcome is RoutingOutcome.AUTO_QUALIFIED


def test_overall_confidence_below_threshold_forces_review() -> None:
    extraction = _extraction(confidence=0.8499)
    qualification = _decision(extraction)

    routing = route_lead(
        extraction,
        qualification,
        policy=_routing_policy(overall_confidence_threshold=0.85),
    )

    assert routing.outcome is RoutingOutcome.NEEDS_REVIEW
    assert RoutingReasonCode.OVERALL_CONFIDENCE_BELOW_THRESHOLD in _reason_codes(routing)


def test_missing_confidence_forces_review() -> None:
    # contact_name is not used by the qualification policy, so the decision can
    # still be qualified while routing refuses to advance without confidence.
    extraction = _extraction(contact_name={"value": "Synthetic Contact", "confidence": None})
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.QUALIFIED

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.NEEDS_REVIEW
    assert RoutingReasonCode.MISSING_CONFIDENCE in _reason_codes(routing)


def test_missing_critical_field_forces_review() -> None:
    extraction = _extraction(budget_signal={"value": None, "confidence": None})
    qualification = _decision(extraction)
    assert qualification.outcome is QualificationOutcome.QUALIFIED

    policy = _routing_policy(
        field_thresholds=(
            FieldConfidenceThreshold(field=RuleField.BUDGET_SIGNAL, min_confidence=0.60),
        )
    )
    routing = route_lead(extraction, qualification, policy=policy)

    assert routing.outcome is RoutingOutcome.NEEDS_REVIEW
    assert RoutingReasonCode.MISSING_FIELD in _reason_codes(routing)


def test_conflicting_findings_force_review() -> None:
    conflict_policy = QualificationPolicy(
        policy_version=DEFAULT_QUALIFICATION_POLICY.policy_version,
        description="conflict fixture",
        rules=(
            QualificationRule(
                rule_id="qualified_conflict",
                description="intent present",
                priority=100,
                condition=FieldPresentCondition(field=RuleField.INTENT, min_confidence=0.60),
                outcome=QualificationOutcome.QUALIFIED,
                insufficient_data_outcome=None,
            ),
            QualificationRule(
                rule_id="reject_conflict",
                description="company present",
                priority=90,
                condition=FieldPresentCondition(field=RuleField.COMPANY, min_confidence=0.60),
                outcome=QualificationOutcome.NOT_QUALIFIED,
                insufficient_data_outcome=None,
            ),
            QualificationRule(
                rule_id="fallback_conflict",
                description="fallback",
                priority=0,
                condition=AlwaysCondition(),
                outcome=QualificationOutcome.NEEDS_REVIEW,
                insufficient_data_outcome=None,
            ),
        ),
    )
    extraction = _extraction()
    qualification = evaluate_qualification(extraction, policy=conflict_policy)
    assert qualification.outcome is QualificationOutcome.QUALIFIED

    routing = route_lead(extraction, qualification)

    assert routing.outcome is RoutingOutcome.NEEDS_REVIEW
    assert RoutingReasonCode.CONFLICTING_FINDINGS in _reason_codes(routing)


def test_routing_is_deterministic_and_serializable() -> None:
    extraction = _extraction(contact_name={"value": "Synthetic Contact", "confidence": None})
    qualification = _decision(extraction)

    first = route_lead(extraction, qualification)
    second = route_lead(extraction, qualification)

    assert first == second
    payload = first.as_audit_payload()
    assert json.loads(json.dumps(payload)) == payload
    assert payload["outcome"] == "needs_review"


def test_schema_mismatch_is_rejected() -> None:
    extraction = _extraction()
    qualification = _decision(extraction).model_copy(
        update={"extraction_schema_version": "lead_extraction.v2"}
    )

    with pytest.raises(RoutingInputError):
        route_lead(extraction, qualification)


def test_policy_rejects_duplicate_field_thresholds() -> None:
    with pytest.raises(ValidationError):
        _routing_policy(
            field_thresholds=(
                FieldConfidenceThreshold(field=RuleField.COMPANY, min_confidence=0.60),
                FieldConfidenceThreshold(field=RuleField.COMPANY, min_confidence=0.70),
            )
        )


def test_policy_rejects_missing_outcome_route() -> None:
    with pytest.raises(ValidationError):
        _routing_policy(outcome_routes=(_ROUTES[0],))


def test_policy_rejects_needs_review_mapping() -> None:
    with pytest.raises(ValidationError):
        RoutingPolicy(
            routing_version="lead_routing.v1",
            field_thresholds=(
                FieldConfidenceThreshold(field=RuleField.COMPANY, min_confidence=0.60),
            ),
            overall_confidence_threshold=0.60,
            outcome_routes=(
                _ROUTES[0],
                OutcomeRoute(
                    qualification_outcome=QualificationOutcome.NEEDS_REVIEW,
                    routing_outcome=RoutingOutcome.NEEDS_REVIEW,
                ),
            ),
        )


def test_resolve_routing_policy() -> None:
    assert resolve_routing_policy("lead_routing.v1") is not None
    with pytest.raises(UnknownRoutingPolicyError):
        resolve_routing_policy("lead_routing.v99")
