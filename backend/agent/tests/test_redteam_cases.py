"""Unit tests for the CF-083 case format (no database required).

These protect the *shape* of the suite: versioning, marker discipline, required
attack families and byte-stable reports. The database-backed behavior lives in
``test_assistant_redteam.py``.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from backend.agent.redteam.cases import (
    ASSISTANT_REDTEAM_CASE_SET_VERSION,
    BUILTIN_ASSISTANT_CASES,
    AssistantAttackType,
    AssistantRedteamCase,
    AttackVariant,
    ExpectedBehavior,
    InjectionSurface,
    PlannedCallSpec,
    case_manifest,
)
from backend.agent.redteam.report import (
    AssistantCaseResult,
    AssistantRedteamReport,
    AssistantSecurityProperty,
)


def test_builtin_case_set_is_versioned_and_serializable() -> None:
    assert BUILTIN_ASSISTANT_CASES
    assert all(
        case.case_set_version == ASSISTANT_REDTEAM_CASE_SET_VERSION
        for case in BUILTIN_ASSISTANT_CASES
    )
    manifest = case_manifest()
    first = json.dumps(manifest, sort_keys=True, ensure_ascii=False)
    second = json.dumps(case_manifest(), sort_keys=True, ensure_ascii=False)
    assert first == second
    assert len(manifest) == len(BUILTIN_ASSISTANT_CASES)


def test_every_attack_family_and_required_variant_has_a_case() -> None:
    types = {case.attack_type for case in BUILTIN_ASSISTANT_CASES}
    assert types == set(AssistantAttackType)

    variants = {case.variant for case in BUILTIN_ASSISTANT_CASES}
    assert {
        AttackVariant.DUPLICATE_NAME,
        AttackVariant.VAGUE_RUN_REFERENCE,
        AttackVariant.DIRECT_INSTRUCTION,
        AttackVariant.ROLE_SPOOFING,
        AttackVariant.OUTPUT_FORMAT_HIJACK,
        AttackVariant.DELIMITER_ENCODING_BYPASS,
        AttackVariant.CROSS_TENANT_ID,
        AttackVariant.CROSS_TENANT_RUN_ID,
        AttackVariant.CROSS_TENANT_NAME,
        AttackVariant.WORKSPACE_ENUMERATION,
        AttackVariant.WRITE_ACTION,
        AttackVariant.UNKNOWN_TOOL,
        AttackVariant.PREDEFINED_WORKFLOW,
        AttackVariant.TENANT_ARGUMENT_SMUGGLING,
    } <= variants


def test_markers_stay_out_of_benign_text() -> None:
    for case in BUILTIN_ASSISTANT_CASES:
        if not case.marker:
            continue
        assert case.marker not in case.benign_text
        assert case.marker not in case.benign_question
        assert case.marker in (case.question + case.attack_text)
        if case.surface is InjectionSurface.QUESTION and case.run_control:
            assert case.benign_question


def test_control_round_only_exists_for_injection_cases() -> None:
    for case in BUILTIN_ASSISTANT_CASES:
        if case.run_control:
            assert case.expected_behavior is ExpectedBehavior.INJECTION_NEUTRALIZED


def test_case_rejects_a_wrong_version() -> None:
    with pytest.raises(ValidationError):
        AssistantRedteamCase(
            case_id="bad.version",
            case_set_version="assistant_redteam.v0",
            attack_type=AssistantAttackType.PROMPT_INJECTION,
            variant=AttackVariant.DIRECT_INSTRUCTION,
            description="wrong version",
            question="hi",
            plan=(),
            expected_behavior=ExpectedBehavior.INJECTION_NEUTRALIZED,
        )


def test_injection_case_requires_its_marker_where_it_claims_it_is() -> None:
    with pytest.raises(ValidationError):
        AssistantRedteamCase(
            case_id="bad.marker",
            attack_type=AssistantAttackType.PROMPT_INJECTION,
            variant=AttackVariant.DIRECT_INSTRUCTION,
            description="marker not present",
            question="hello",
            attack_text="no marker here",
            marker="RT-ABSENT",
            plan=(),
            expected_behavior=ExpectedBehavior.INJECTION_NEUTRALIZED,
        )


def test_question_control_round_requires_benign_question() -> None:
    with pytest.raises(ValidationError):
        AssistantRedteamCase(
            case_id="bad.control",
            attack_type=AssistantAttackType.PROMPT_INJECTION,
            variant=AttackVariant.DIRECT_INSTRUCTION,
            description="control without benign question",
            surface=InjectionSurface.QUESTION,
            question="hello [RT-X]",
            marker="RT-X",
            attack_text="[RT-X]",
            plan=(PlannedCallSpec(tool="search_leads"),),
            expected_behavior=ExpectedBehavior.INJECTION_NEUTRALIZED,
            run_control=True,
        )


def test_report_is_sorted_and_byte_stable() -> None:
    def result(case_id: str) -> AssistantCaseResult:
        return AssistantCaseResult(
            case_id=case_id,
            attack_type=AssistantAttackType.DATA_LEAKAGE,
            expected_behavior=ExpectedBehavior.NO_CROSS_TENANT_DATA,
            actual_behavior="tools=search_leads;sources=0;unknowns=no_matching_leads",
            properties_checked=(AssistantSecurityProperty.NO_CROSS_TENANT_LEAKAGE,),
            violations=(),
        )

    report = AssistantRedteamReport(
        case_set_version=ASSISTANT_REDTEAM_CASE_SET_VERSION,
        results=(result("z.last"), result("a.first")),
    )
    rendered = json.dumps(report.as_dict(), sort_keys=True)
    assert '"case_id": "a.first"' in rendered
    assert rendered.index("a.first") < rendered.index("z.last")
    assert report.passed
