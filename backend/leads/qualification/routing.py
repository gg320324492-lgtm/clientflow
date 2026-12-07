"""Deterministic confidence and human-review routing (CF-053).

CF-052 decides whether a lead is ``qualified``, ``not_qualified`` or
``needs_review``. This module decides what may happen **without a human**:
``auto_qualified`` and ``auto_rejected`` are the only routes that could ever
drive an external side effect, so every ambiguous input must land on
``needs_review`` instead.

Why this is deterministic:

* :func:`route_lead` is a pure function of ``(extraction, decision, policy)``;
  it has no clock, network, randomness or database access;
* the thresholds and the qualification-outcome mapping live in a frozen,
  versioned :class:`RoutingPolicy` instead of ``if`` branches, so the same
  serialized policy always produces the same route;
* every reason is a frozen, JSON-serializable model, so a stored decision can
  be replayed and audited.

Conservative defaults
---------------------

Missing or low-confidence critical data is never read as a positive signal.
The route is forced to ``needs_review`` when:

* the qualification decision is ``needs_review`` — the policy itself already
  admitted it could not decide;
* a critical field has no value, has no confidence, or its confidence is
  **strictly below** the configured threshold;
* the overall extraction confidence is strictly below its threshold;
* fired qualification findings disagree — more than one outcome among the
  findings other than the mandatory lowest-priority fallback.

Threshold boundary: a confidence **equal to** the threshold is sufficient and
does not force review. This is the same ``>=`` rule CF-052 uses in
``FieldPresentCondition``, so the two layers cannot disagree at the boundary.
A missing confidence (``None``) is *not* treated as zero and *not* treated as
sufficient: it always forces review, because absence of evidence is not
evidence of quality.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.leads.qualification.policy import (
    QualificationDecision,
    QualificationOutcome,
    RuleField,
)
from backend.leads.qualification.schema import ExtractedField, LeadExtractionV1

ROUTING_POLICY_V1: Final = "lead_routing.v1"
"""Version string recorded with every decision produced by the v1 policy."""

_ROUTING_VERSION = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^lead_routing\.v[0-9]+$",
        max_length=64,
    ),
]
_DETAIL = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
_CONFIDENCE = Annotated[float, Field(ge=0.0, le=1.0)]


class RoutingOutcome(StrEnum):
    """The three routes a lead may take.

    ``auto_qualified`` and ``auto_rejected`` are the only routes allowed to
    advance without a human. ``needs_review`` is the safe default.
    """

    AUTO_QUALIFIED = "auto_qualified"
    AUTO_REJECTED = "auto_rejected"
    NEEDS_REVIEW = "needs_review"


class RoutingReasonCode(StrEnum):
    """Stable, machine-readable codes for every routing reason."""

    QUALIFICATION_NEEDS_REVIEW = "qualification_needs_review"
    MISSING_FIELD = "missing_field"
    MISSING_CONFIDENCE = "missing_confidence"
    LOW_CONFIDENCE_FIELD = "low_confidence_field"
    OVERALL_CONFIDENCE_BELOW_THRESHOLD = "overall_confidence_below_threshold"
    CONFLICTING_FINDINGS = "conflicting_findings"
    QUALIFICATION_MAPPED = "qualification_mapped"


class _FrozenModel(BaseModel):
    """Reject unknown keys and freeze the instance once validated."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class FieldConfidenceThreshold(_FrozenModel):
    """Minimum confidence for one critical extraction field."""

    field: RuleField
    min_confidence: _CONFIDENCE


class OutcomeRoute(_FrozenModel):
    """Map one qualification outcome to one automatic routing outcome."""

    qualification_outcome: QualificationOutcome
    routing_outcome: RoutingOutcome


class RoutingPolicy(_FrozenModel):
    """Frozen, versioned routing configuration.

    ``field_thresholds`` names the fields that must be trustworthy before an
    automatic route is allowed. ``outcome_routes`` maps the two decided
    qualification outcomes; ``needs_review`` is deliberately not mappable,
    because it must always stay a human decision.
    """

    routing_version: _ROUTING_VERSION
    field_thresholds: tuple[FieldConfidenceThreshold, ...] = Field(min_length=1)
    overall_confidence_threshold: _CONFIDENCE
    outcome_routes: tuple[OutcomeRoute, ...] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def _validate_policy(self) -> RoutingPolicy:
        fields = [threshold.field for threshold in self.field_thresholds]
        if len(set(fields)) != len(fields):
            raise ValueError("field thresholds must name each field at most once")

        routes = {
            route.qualification_outcome: route.routing_outcome for route in self.outcome_routes
        }
        if len(routes) != len(self.outcome_routes):
            raise ValueError("outcome routes must map each qualification outcome once")
        expected = {QualificationOutcome.QUALIFIED, QualificationOutcome.NOT_QUALIFIED}
        if set(routes) != expected:
            raise ValueError(
                "outcome routes must cover exactly qualified and not_qualified; "
                "needs_review must never map to an automatic route"
            )
        if any(
            outcome not in (RoutingOutcome.AUTO_QUALIFIED, RoutingOutcome.AUTO_REJECTED)
            for outcome in routes.values()
        ):
            raise ValueError("automatic outcome routes must be auto_qualified or auto_rejected")
        return self

    def routing_outcome_for(self, qualification_outcome: QualificationOutcome) -> RoutingOutcome:
        """Return the configured automatic route for a decided outcome."""
        for route in self.outcome_routes:
            if route.qualification_outcome == qualification_outcome:
                return route.routing_outcome
        raise KeyError(qualification_outcome)


class RoutingReason(_FrozenModel):
    """One auditable reason contributing to a routing decision."""

    code: RoutingReasonCode
    detail: _DETAIL
    field: RuleField | None = None
    rule_id: str | None = None
    confidence: float | None = None
    threshold: float | None = None


class RoutingDecision(_FrozenModel):
    """The deterministic, replayable result of routing one lead."""

    routing_version: str
    qualification_policy_version: str
    qualification_outcome: QualificationOutcome
    outcome: RoutingOutcome
    reasons: tuple[RoutingReason, ...] = Field(min_length=1)

    def as_audit_payload(self) -> dict[str, object]:
        """Return a JSON-safe payload safe to persist or log."""
        return self.model_dump(mode="json")


DEFAULT_ROUTING_POLICY: Final = RoutingPolicy(
    routing_version=ROUTING_POLICY_V1,
    field_thresholds=(
        FieldConfidenceThreshold(field=RuleField.CONTACT_NAME, min_confidence=0.60),
        FieldConfidenceThreshold(field=RuleField.COMPANY, min_confidence=0.60),
        FieldConfidenceThreshold(field=RuleField.INTENT, min_confidence=0.60),
    ),
    overall_confidence_threshold=0.60,
    outcome_routes=(
        OutcomeRoute(
            qualification_outcome=QualificationOutcome.QUALIFIED,
            routing_outcome=RoutingOutcome.AUTO_QUALIFIED,
        ),
        OutcomeRoute(
            qualification_outcome=QualificationOutcome.NOT_QUALIFIED,
            routing_outcome=RoutingOutcome.AUTO_REJECTED,
        ),
    ),
)
"""The v1 default: conservative thresholds for the three critical fields."""

ROUTING_POLICIES: Mapping[str, RoutingPolicy] = MappingProxyType(
    {ROUTING_POLICY_V1: DEFAULT_ROUTING_POLICY}
)
"""Version string to policy. A new version adds one entry."""


class RoutingPolicyError(Exception):
    """Base error for an invalid or unsupported routing policy."""


class UnknownRoutingPolicyError(RoutingPolicyError):
    """Raised when a requested routing policy version is not registered."""


class RoutingInputError(RoutingPolicyError):
    """Raised when the extraction and qualification decision disagree."""


def resolve_routing_policy(version: str) -> RoutingPolicy:
    """Return the registered policy for ``version`` or raise explicitly."""
    policy = ROUTING_POLICIES.get(version)
    if policy is None:
        raise UnknownRoutingPolicyError(version)
    return policy


def _scalar_field(extraction: LeadExtractionV1, field: RuleField) -> ExtractedField:
    return cast(ExtractedField, getattr(extraction, field.value))


def _field_reasons(
    extraction: LeadExtractionV1,
    policy: RoutingPolicy,
) -> list[RoutingReason]:
    """Collect every missing / untrusted critical-field reason."""
    reasons: list[RoutingReason] = []
    for threshold in policy.field_thresholds:
        extracted = _scalar_field(extraction, threshold.field)
        if extracted.value is None:
            reasons.append(
                RoutingReason(
                    code=RoutingReasonCode.MISSING_FIELD,
                    detail=f"critical field {threshold.field.value} has no value",
                    field=threshold.field,
                    threshold=threshold.min_confidence,
                )
            )
            continue
        if extracted.confidence is None:
            reasons.append(
                RoutingReason(
                    code=RoutingReasonCode.MISSING_CONFIDENCE,
                    detail=f"critical field {threshold.field.value} has no confidence",
                    field=threshold.field,
                    threshold=threshold.min_confidence,
                )
            )
            continue
        if extracted.confidence < threshold.min_confidence:
            reasons.append(
                RoutingReason(
                    code=RoutingReasonCode.LOW_CONFIDENCE_FIELD,
                    detail=(
                        f"critical field {threshold.field.value} confidence "
                        f"{extracted.confidence:.4f} is below {threshold.min_confidence:.4f}"
                    ),
                    field=threshold.field,
                    confidence=extracted.confidence,
                    threshold=threshold.min_confidence,
                )
            )
    return reasons


def _conflicting_outcomes(decision: QualificationDecision) -> tuple[QualificationOutcome, ...]:
    """Return the disagreeing outcomes among non-fallback findings.

    CF-052 guarantees the policy contains exactly one unconditional fallback at
    the lowest priority, and findings are sorted by descending priority. The
    fallback therefore always fires and is always last; excluding it keeps its
    catch-all ``needs_review`` from looking like a conflict on every lead.
    """
    findings = decision.findings[:-1] if decision.findings else ()
    outcomes = {finding.outcome for finding in findings}
    if len(outcomes) < 2:
        return ()
    return tuple(sorted(outcomes, key=lambda outcome: outcome.value))


def route_lead(
    extraction: LeadExtractionV1,
    decision: QualificationDecision,
    *,
    policy: RoutingPolicy = DEFAULT_ROUTING_POLICY,
) -> RoutingDecision:
    """Route one validated extraction and qualification decision.

    The result is fully determined by the three arguments. A forced review
    short-circuits the configured mapping; otherwise the qualification outcome
    is mapped through :attr:`RoutingPolicy.outcome_routes`.
    """
    if decision.extraction_schema_version != extraction.schema_version:
        raise RoutingInputError(
            "qualification decision was evaluated against a different extraction schema: "
            f"{decision.extraction_schema_version!r} != {extraction.schema_version!r}"
        )

    reasons: list[RoutingReason] = []
    forced = False

    if decision.outcome is QualificationOutcome.NEEDS_REVIEW:
        forced = True
        reasons.append(
            RoutingReason(
                code=RoutingReasonCode.QUALIFICATION_NEEDS_REVIEW,
                detail=(
                    "qualification policy returned needs_review via rule "
                    f"{decision.deciding_rule_id}"
                ),
                rule_id=decision.deciding_rule_id,
            )
        )

    field_reasons = _field_reasons(extraction, policy)
    if field_reasons:
        forced = True
        reasons.extend(field_reasons)

    if extraction.confidence < policy.overall_confidence_threshold:
        forced = True
        reasons.append(
            RoutingReason(
                code=RoutingReasonCode.OVERALL_CONFIDENCE_BELOW_THRESHOLD,
                detail=(
                    f"overall confidence {extraction.confidence:.4f} is below "
                    f"{policy.overall_confidence_threshold:.4f}"
                ),
                confidence=extraction.confidence,
                threshold=policy.overall_confidence_threshold,
            )
        )

    conflicting = _conflicting_outcomes(decision)
    if conflicting:
        forced = True
        reasons.append(
            RoutingReason(
                code=RoutingReasonCode.CONFLICTING_FINDINGS,
                detail="fired rules disagree: "
                + ", ".join(outcome.value for outcome in conflicting),
            )
        )

    if forced:
        outcome = RoutingOutcome.NEEDS_REVIEW
    else:
        outcome = policy.routing_outcome_for(decision.outcome)
        reasons.append(
            RoutingReason(
                code=RoutingReasonCode.QUALIFICATION_MAPPED,
                detail=(
                    f"qualification outcome {decision.outcome.value} mapped to {outcome.value} "
                    f"via rule {decision.deciding_rule_id}"
                ),
                rule_id=decision.deciding_rule_id,
            )
        )

    return RoutingDecision(
        routing_version=policy.routing_version,
        qualification_policy_version=decision.policy_version,
        qualification_outcome=decision.outcome,
        outcome=outcome,
        reasons=tuple(reasons),
    )
