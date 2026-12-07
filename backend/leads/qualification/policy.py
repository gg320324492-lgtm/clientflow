"""Deterministic qualification policy (CF-052).

The model extracts fields; it never decides whether a lead may be contacted.
This module turns a validated :class:`~backend.leads.qualification.schema.LeadExtractionV1`
into a qualification verdict using a declarative, versioned rule set evaluated
by plain Python.

Why this is deterministic:

* evaluation is a pure function of ``(extraction, policy)`` — no AI call, no
  network, no clock, no randomness and no database access;
* rules are frozen Pydantic models, so they cannot be mutated between runs and
  the same serialized policy always rehydrates to the same rule set;
* rules are evaluated in descending explicit priority, never in tuple order,
  and every priority must be unique. There is no "last write wins" behaviour:
  a tie is rejected when the policy is built instead of being resolved
  implicitly;
* the decision records a SHA-256 fingerprint of its canonical JSON, and the
  input fingerprint is derived only from the validated extraction.

Conflict handling is explicit. Multiple rules may fire; the highest-priority
fired rule decides, and every fired rule is recorded in the decision so an
auditor can see the losing findings too.

Missing data is never treated as satisfied:

* a scalar field with no value, no confidence, or confidence below the rule's
  ``min_confidence`` yields ``INSUFFICIENT_DATA`` for predicates that need a
  trustworthy value;
* every rule must declare ``insufficient_data_outcome`` explicitly — either a
  verdict or ``None`` meaning "ignore an unresolved rule";
* ``FieldMissingOrUncertainCondition`` is the predicate for rules whose job is
  to catch missing or low-confidence input.

Every policy must contain exactly one unconditional fallback rule at the
lowest priority. That makes "no rule matched" impossible: each decision names
the rule that supports it, so no conclusion can exist without rule backing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.leads.qualification.schema import ExtractedField, LeadExtractionV1

QUALIFICATION_POLICY_V1: Final = "qualification_policy.v1"
"""Version string recorded with every decision produced by the v1 policy."""

_POLICY_VERSION = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^qualification_policy\.v[0-9]+$",
        max_length=64,
    ),
]
_RULE_ID = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]{2,63}$"),
]
_DESCRIPTION = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
_CONFIDENCE = Annotated[float, Field(ge=0.0, le=1.0)]
_KEYWORD = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
]
_KEYWORDS = Annotated[tuple[_KEYWORD, ...], Field(min_length=1, max_length=20)]
_FINGERPRINT = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class QualificationOutcome(StrEnum):
    """The only user-facing qualification verdicts (see WP5 state machines)."""

    QUALIFIED = "qualified"
    NOT_QUALIFIED = "not_qualified"
    NEEDS_REVIEW = "needs_review"


class ConditionResult(StrEnum):
    """Three-valued truth of a rule condition.

    ``INSUFFICIENT_DATA`` is distinct from ``NOT_MATCHED`` on purpose: an
    absent or low-confidence field is not evidence that a condition is false.
    """

    MATCHED = "matched"
    NOT_MATCHED = "not_matched"
    INSUFFICIENT_DATA = "insufficient_data"


class FindingBasis(StrEnum):
    """Why a rule fired."""

    CONDITION_MATCHED = "condition_matched"
    INSUFFICIENT_DATA = "insufficient_data"


class RuleField(StrEnum):
    """Scalar extraction fields a condition may inspect.

    ``key_needs`` and the overall ``confidence`` are handled by dedicated
    predicates because they are not single :class:`ExtractedField` values.
    """

    CONTACT_NAME = "contact_name"
    COMPANY = "company"
    INTENT = "intent"
    BUDGET_SIGNAL = "budget_signal"
    TIMELINE = "timeline"


class ConditionKind(StrEnum):
    """Discriminator values for the declarative condition tree."""

    ALWAYS = "always"
    FIELD_PRESENT = "field_present"
    FIELD_ABSENT = "field_absent"
    FIELD_MISSING_OR_UNCERTAIN = "field_missing_or_uncertain"
    TEXT_CONTAINS_ANY = "text_contains_any"
    KEY_NEEDS_CONTAIN_ANY = "key_needs_contain_any"
    OVERALL_CONFIDENCE_BELOW = "overall_confidence_below"
    ALL_OF = "all_of"
    ANY_OF = "any_of"
    NOT = "not"


class _FrozenModel(BaseModel):
    """Reject unknown keys and freeze the instance once validated."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class _ConditionBase(_FrozenModel):
    kind: ConditionKind


class AlwaysCondition(_ConditionBase):
    """Unconditional predicate, used for the mandatory fallback rule."""

    kind: Literal[ConditionKind.ALWAYS] = ConditionKind.ALWAYS


class FieldPresentCondition(_ConditionBase):
    """The field has a value whose confidence reaches ``min_confidence``."""

    kind: Literal[ConditionKind.FIELD_PRESENT] = ConditionKind.FIELD_PRESENT
    field: RuleField
    min_confidence: _CONFIDENCE


class FieldAbsentCondition(_ConditionBase):
    """The field is known to be empty.

    A present but low-confidence value is ``INSUFFICIENT_DATA`` rather than
    "absent": the engine cannot prove either state.
    """

    kind: Literal[ConditionKind.FIELD_ABSENT] = ConditionKind.FIELD_ABSENT
    field: RuleField
    min_confidence: _CONFIDENCE


class FieldMissingOrUncertainCondition(_ConditionBase):
    """The field is empty, has no confidence, or is below ``min_confidence``.

    This predicate deliberately absorbs low confidence as ``MATCHED``; it is
    the explicit way for a rule to say "missing or shaky input forces my
    outcome" without silently treating the field as satisfied or false.
    """

    kind: Literal[ConditionKind.FIELD_MISSING_OR_UNCERTAIN] = (
        ConditionKind.FIELD_MISSING_OR_UNCERTAIN
    )
    field: RuleField
    min_confidence: _CONFIDENCE


class TextContainsAnyCondition(_ConditionBase):
    """A trusted text value contains at least one keyword (case-insensitive).

    Matching is plain ``str.casefold()`` substring containment: no regex, no
    locale-dependent collation, no tokenizer, so the same text always yields
    the same match. An absent or untrusted value is ``INSUFFICIENT_DATA``.
    """

    kind: Literal[ConditionKind.TEXT_CONTAINS_ANY] = ConditionKind.TEXT_CONTAINS_ANY
    field: RuleField
    keywords: _KEYWORDS
    min_confidence: _CONFIDENCE


class KeyNeedsContainAnyCondition(_ConditionBase):
    """At least one extracted key need contains one keyword (case-insensitive).

    An empty ``key_needs`` tuple is ``INSUFFICIENT_DATA``: "nothing was
    extracted" is not evidence that no need exists.
    """

    kind: Literal[ConditionKind.KEY_NEEDS_CONTAIN_ANY] = ConditionKind.KEY_NEEDS_CONTAIN_ANY
    keywords: _KEYWORDS


class OverallConfidenceBelowCondition(_ConditionBase):
    """The extraction-wide confidence is strictly below ``threshold``."""

    kind: Literal[ConditionKind.OVERALL_CONFIDENCE_BELOW] = ConditionKind.OVERALL_CONFIDENCE_BELOW
    threshold: _CONFIDENCE


class AllOfCondition(_ConditionBase):
    """``MATCHED`` only when every child matches; any false child wins."""

    kind: Literal[ConditionKind.ALL_OF] = ConditionKind.ALL_OF
    conditions: tuple[Condition, ...] = Field(min_length=1)


class AnyOfCondition(_ConditionBase):
    """``MATCHED`` when a child matches; unresolved children stay unresolved."""

    kind: Literal[ConditionKind.ANY_OF] = ConditionKind.ANY_OF
    conditions: tuple[Condition, ...] = Field(min_length=1)


class NotCondition(_ConditionBase):
    """Logical negation that preserves ``INSUFFICIENT_DATA``."""

    kind: Literal[ConditionKind.NOT] = ConditionKind.NOT
    condition: Condition


Condition = Annotated[
    AlwaysCondition
    | FieldPresentCondition
    | FieldAbsentCondition
    | FieldMissingOrUncertainCondition
    | TextContainsAnyCondition
    | KeyNeedsContainAnyCondition
    | OverallConfidenceBelowCondition
    | AllOfCondition
    | AnyOfCondition
    | NotCondition,
    Field(discriminator="kind"),
]

# The recursive conditions refer to the alias above, so resolve the forward
# references once every class exists.
AllOfCondition.model_rebuild()
AnyOfCondition.model_rebuild()
NotCondition.model_rebuild()


class QualificationRule(_FrozenModel):
    """One declarative rule.

    ``insufficient_data_outcome`` is required (it may be ``None``) so every
    author has to state what happens when the input cannot be trusted. A
    ``None`` means the rule is ignored in that case; another rule must then
    account for the missing data.
    """

    rule_id: _RULE_ID
    description: _DESCRIPTION
    priority: Annotated[int, Field(ge=0, le=10_000)]
    condition: Condition
    outcome: QualificationOutcome
    insufficient_data_outcome: QualificationOutcome | None


class QualificationPolicy(_FrozenModel):
    """A versioned, serializable rule set.

    Validation guarantees the properties the engine relies on:

    * rule ids and priorities are unique, so priority alone always breaks a
      conflict (no implicit tie-break by declaration order);
    * exactly one unconditional fallback rule exists and it has the lowest
      priority, so a decision can never be produced without rule support.
    """

    policy_version: _POLICY_VERSION
    description: _DESCRIPTION
    rules: Annotated[tuple[QualificationRule, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _validate_rule_set(self) -> QualificationPolicy:
        rule_ids = [rule.rule_id for rule in self.rules]
        if len(set(rule_ids)) != len(rule_ids):
            raise ValueError("rule ids must be unique")

        priorities = [rule.priority for rule in self.rules]
        if len(set(priorities)) != len(priorities):
            raise ValueError(
                "rule priorities must be unique; conflicts are resolved by priority, "
                "so a tie would require an implicit tie-break"
            )

        fallback_rules = [
            rule for rule in self.rules if isinstance(rule.condition, AlwaysCondition)
        ]
        if len(fallback_rules) != 1:
            raise ValueError("policy must contain exactly one unconditional fallback rule")
        fallback = fallback_rules[0]
        lowest_priority = min(priorities)
        if fallback.priority != lowest_priority:
            raise ValueError("the fallback rule must have the lowest priority")

        return self


QualificationRule.model_rebuild()
QualificationPolicy.model_rebuild()


class QualificationPolicyError(Exception):
    """Base error for an invalid or unsupported qualification policy."""


class UnknownQualificationPolicyError(QualificationPolicyError):
    """Raised when a requested policy version is not registered."""


class NoQualificationRuleFiredError(QualificationPolicyError):
    """Defensive guard: a validated policy always has a matching fallback."""


class RuleFinding(_FrozenModel):
    """One rule that fired, including rules that lost the priority contest."""

    rule_id: str
    description: str
    priority: int
    outcome: QualificationOutcome
    basis: FindingBasis
    condition_result: ConditionResult


class QualificationDecision(_FrozenModel):
    """The auditable, replayable result of evaluating one extraction.

    ``findings`` is ordered by descending priority; ``findings[0]`` is the
    deciding rule and its ``rule_id`` matches ``deciding_rule_id``. Every
    finding is recorded, so conflicting lower-priority rules remain visible.
    """

    policy_version: str
    extraction_schema_version: str
    outcome: QualificationOutcome
    deciding_rule_id: str
    findings: tuple[RuleFinding, ...]
    evaluated_rule_ids: tuple[str, ...]
    input_fingerprint: _FINGERPRINT
    decision_fingerprint: _FINGERPRINT

    def as_audit_payload(self) -> dict[str, object]:
        """Return a JSON-safe payload safe to persist or log."""
        return self.model_dump(mode="json")


def _scalar_field(extraction: LeadExtractionV1, field: RuleField) -> ExtractedField:
    """Return the typed scalar field named by ``field``.

    :class:`RuleField` only enumerates scalar ``ExtractedField`` properties, and
    a test asserts that mapping stays complete as the schema evolves.
    """
    return cast(ExtractedField, getattr(extraction, field.value))


def _is_trusted(extracted: ExtractedField, min_confidence: float) -> bool:
    """Whether a value exists and carries enough confidence to be relied on."""
    if extracted.value is None or extracted.confidence is None:
        return False
    return extracted.confidence >= min_confidence


def _contains_any(text: str, keywords: tuple[str, ...]) -> bool:
    """Deterministic case-insensitive substring match."""
    haystack = text.casefold()
    return any(keyword.casefold() in haystack for keyword in keywords)


def evaluate_condition(condition: Condition, extraction: LeadExtractionV1) -> ConditionResult:
    """Evaluate one condition tree to a three-valued result.

    Exposed for tests and for callers that need to explain a single predicate.
    It is pure: the extraction and the condition are the only inputs.
    """
    if isinstance(condition, AlwaysCondition):
        return ConditionResult.MATCHED

    if isinstance(condition, FieldPresentCondition):
        extracted = _scalar_field(extraction, condition.field)
        if extracted.value is None:
            return ConditionResult.NOT_MATCHED
        if not _is_trusted(extracted, condition.min_confidence):
            return ConditionResult.INSUFFICIENT_DATA
        return ConditionResult.MATCHED

    if isinstance(condition, FieldAbsentCondition):
        extracted = _scalar_field(extraction, condition.field)
        if extracted.value is None:
            return ConditionResult.MATCHED
        if not _is_trusted(extracted, condition.min_confidence):
            return ConditionResult.INSUFFICIENT_DATA
        return ConditionResult.NOT_MATCHED

    if isinstance(condition, FieldMissingOrUncertainCondition):
        extracted = _scalar_field(extraction, condition.field)
        if extracted.value is None:
            return ConditionResult.MATCHED
        if not _is_trusted(extracted, condition.min_confidence):
            return ConditionResult.MATCHED
        return ConditionResult.NOT_MATCHED

    if isinstance(condition, TextContainsAnyCondition):
        extracted = _scalar_field(extraction, condition.field)
        if not _is_trusted(extracted, condition.min_confidence):
            return ConditionResult.INSUFFICIENT_DATA
        # ``_is_trusted`` guarantees both value and confidence are present.
        assert extracted.value is not None
        return (
            ConditionResult.MATCHED
            if _contains_any(extracted.value, condition.keywords)
            else ConditionResult.NOT_MATCHED
        )

    if isinstance(condition, KeyNeedsContainAnyCondition):
        if not extraction.key_needs:
            return ConditionResult.INSUFFICIENT_DATA
        matched = any(
            keyword.casefold() in need.casefold()
            for keyword in condition.keywords
            for need in extraction.key_needs
        )
        return ConditionResult.MATCHED if matched else ConditionResult.NOT_MATCHED

    if isinstance(condition, OverallConfidenceBelowCondition):
        if extraction.confidence < condition.threshold:
            return ConditionResult.MATCHED
        return ConditionResult.NOT_MATCHED

    if isinstance(condition, AllOfCondition):
        results = [evaluate_condition(child, extraction) for child in condition.conditions]
        if ConditionResult.NOT_MATCHED in results:
            return ConditionResult.NOT_MATCHED
        if ConditionResult.INSUFFICIENT_DATA in results:
            return ConditionResult.INSUFFICIENT_DATA
        return ConditionResult.MATCHED

    if isinstance(condition, AnyOfCondition):
        results = [evaluate_condition(child, extraction) for child in condition.conditions]
        if ConditionResult.MATCHED in results:
            return ConditionResult.MATCHED
        if ConditionResult.INSUFFICIENT_DATA in results:
            return ConditionResult.INSUFFICIENT_DATA
        return ConditionResult.NOT_MATCHED

    # The discriminated union leaves exactly one remaining variant.
    negation = evaluate_condition(condition.condition, extraction)
    if negation is ConditionResult.MATCHED:
        return ConditionResult.NOT_MATCHED
    if negation is ConditionResult.NOT_MATCHED:
        return ConditionResult.MATCHED
    return ConditionResult.INSUFFICIENT_DATA


def _canonical_json(payload: object) -> str:
    """Serialize to canonical JSON so fingerprints do not depend on key order."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _sha256(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def extraction_fingerprint(extraction: LeadExtractionV1) -> str:
    """Stable SHA-256 over the validated extraction payload."""
    return _sha256(extraction.model_dump(mode="json"))


def evaluate_qualification(
    extraction: LeadExtractionV1,
    *,
    policy: QualificationPolicy | None = None,
) -> QualificationDecision:
    """Map one validated extraction to a deterministic qualification verdict.

    ``policy`` defaults to :data:`DEFAULT_QUALIFICATION_POLICY`; callers that
    replay history pass the exact stored policy instead.
    """
    active_policy = DEFAULT_QUALIFICATION_POLICY if policy is None else policy

    # Descending explicit priority; priorities are unique by policy validation,
    # so this order is total and independent of how rules were declared.
    ordered_rules = sorted(active_policy.rules, key=lambda rule: (-rule.priority, rule.rule_id))

    findings: list[RuleFinding] = []
    evaluated_rule_ids: list[str] = []
    for rule in ordered_rules:
        evaluated_rule_ids.append(rule.rule_id)
        result = evaluate_condition(rule.condition, extraction)

        basis: FindingBasis | None = None
        outcome: QualificationOutcome | None = None
        if result is ConditionResult.MATCHED:
            basis = FindingBasis.CONDITION_MATCHED
            outcome = rule.outcome
        elif (
            result is ConditionResult.INSUFFICIENT_DATA
            and rule.insufficient_data_outcome is not None
        ):
            basis = FindingBasis.INSUFFICIENT_DATA
            outcome = rule.insufficient_data_outcome

        if basis is None or outcome is None:
            continue

        findings.append(
            RuleFinding(
                rule_id=rule.rule_id,
                description=rule.description,
                priority=rule.priority,
                outcome=outcome,
                basis=basis,
                condition_result=result,
            )
        )

    if not findings:
        # Unreachable for a validated policy: the fallback is unconditional and
        # has no way to stay unresolved. Fail loudly rather than invent a rule.
        raise NoQualificationRuleFiredError(
            f"policy {active_policy.policy_version!r} produced no finding"
        )

    deciding = findings[0]
    input_fingerprint = extraction_fingerprint(extraction)
    fingerprint_payload: dict[str, object] = {
        "policy_version": active_policy.policy_version,
        "extraction_schema_version": extraction.schema_version,
        "outcome": deciding.outcome.value,
        "deciding_rule_id": deciding.rule_id,
        "findings": [finding.model_dump(mode="json") for finding in findings],
        "evaluated_rule_ids": evaluated_rule_ids,
        "input_fingerprint": input_fingerprint,
    }

    return QualificationDecision(
        policy_version=active_policy.policy_version,
        extraction_schema_version=extraction.schema_version,
        outcome=deciding.outcome,
        deciding_rule_id=deciding.rule_id,
        findings=tuple(findings),
        evaluated_rule_ids=tuple(evaluated_rule_ids),
        input_fingerprint=input_fingerprint,
        decision_fingerprint=_sha256(fingerprint_payload),
    )


def resolve_policy(policy_version: str) -> QualificationPolicy:
    """Return the registered policy for ``policy_version``.

    Replaying an old decision requires the exact policy that produced it, so an
    unknown version is an explicit error rather than a silent fallback.
    """
    try:
        return POLICIES[policy_version]
    except KeyError:
        raise UnknownQualificationPolicyError(
            f"unknown qualification policy version: {policy_version!r}"
        ) from None


DEFAULT_QUALIFICATION_POLICY: Final = QualificationPolicy(
    policy_version=QUALIFICATION_POLICY_V1,
    description=(
        "v1 默认策略：低置信度、缺失意图或公司信息转人工复核；"
        "明确否定意向判为不合格；演示或询价请求、意图加时间线判为合格。"
    ),
    rules=(
        QualificationRule(
            rule_id="review_low_overall_confidence",
            description="整体抽取置信度低于 0.50，数据不足以自动判定，转人工复核。",
            priority=100,
            condition=OverallConfidenceBelowCondition(threshold=0.50),
            outcome=QualificationOutcome.NEEDS_REVIEW,
            insufficient_data_outcome=None,
        ),
        QualificationRule(
            rule_id="review_missing_or_uncertain_intent",
            description="意图缺失或置信度低于 0.60，无法确认购买意向，转人工复核。",
            priority=90,
            condition=FieldMissingOrUncertainCondition(field=RuleField.INTENT, min_confidence=0.60),
            outcome=QualificationOutcome.NEEDS_REVIEW,
            insufficient_data_outcome=None,
        ),
        QualificationRule(
            rule_id="review_missing_or_uncertain_company",
            description="公司缺失或置信度低于 0.60，无法核对主体，转人工复核。",
            priority=80,
            condition=FieldMissingOrUncertainCondition(
                field=RuleField.COMPANY, min_confidence=0.60
            ),
            outcome=QualificationOutcome.NEEDS_REVIEW,
            insufficient_data_outcome=None,
        ),
        QualificationRule(
            rule_id="not_qualified_negative_intent",
            description="意图中出现退订、不感兴趣、无预算或垃圾信息信号，判为不合格。",
            priority=70,
            condition=TextContainsAnyCondition(
                field=RuleField.INTENT,
                keywords=("unsubscribe", "not interested", "no budget", "spam"),
                min_confidence=0.60,
            ),
            outcome=QualificationOutcome.NOT_QUALIFIED,
            insufficient_data_outcome=None,
        ),
        QualificationRule(
            rule_id="qualified_demo_or_pricing_request",
            description="意图或关键需求明确提到演示、报价或定价，判为合格。",
            priority=60,
            condition=AnyOfCondition(
                conditions=(
                    TextContainsAnyCondition(
                        field=RuleField.INTENT,
                        keywords=("demo", "pricing", "quote"),
                        min_confidence=0.60,
                    ),
                    KeyNeedsContainAnyCondition(keywords=("demo", "pricing", "quote")),
                )
            ),
            outcome=QualificationOutcome.QUALIFIED,
            insufficient_data_outcome=None,
        ),
        QualificationRule(
            rule_id="qualified_intent_with_timeline",
            description="意图与时间线都可信，判为合格。",
            priority=50,
            condition=AllOfCondition(
                conditions=(
                    FieldPresentCondition(field=RuleField.INTENT, min_confidence=0.60),
                    FieldPresentCondition(field=RuleField.TIMELINE, min_confidence=0.60),
                )
            ),
            outcome=QualificationOutcome.QUALIFIED,
            insufficient_data_outcome=None,
        ),
        QualificationRule(
            rule_id="review_no_rule_matched",
            description="没有任何规则给出结论，转人工复核（兜底规则）。",
            priority=0,
            condition=AlwaysCondition(),
            outcome=QualificationOutcome.NEEDS_REVIEW,
            insufficient_data_outcome=None,
        ),
    ),
)

POLICIES: Mapping[str, QualificationPolicy] = MappingProxyType(
    {DEFAULT_QUALIFICATION_POLICY.policy_version: DEFAULT_QUALIFICATION_POLICY}
)
"""Registered policies by version. A new version adds one entry."""
