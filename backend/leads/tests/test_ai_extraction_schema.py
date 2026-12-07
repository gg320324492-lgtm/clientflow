"""Versioned extraction schema tests (CF-050).

Malformed and unknown fields must be rejected; nullable fields must stay
explicitly null rather than turning into guessed values; the embedded schema
version must match the one the gateway asked for.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.leads.qualification import (
    EXTRACTION_SCHEMA_V1,
    LeadExtractionV1,
    UnknownExtractionSchemaVersionError,
    validate_extraction_payload,
)
from backend.leads.qualification.mock import synthetic_extraction_payload


def _validated(payload: object) -> LeadExtractionV1:
    return validate_extraction_payload(payload, schema_version=EXTRACTION_SCHEMA_V1)


def test_complete_synthetic_payload_is_valid() -> None:
    extraction = _validated(synthetic_extraction_payload())

    assert extraction.schema_version == EXTRACTION_SCHEMA_V1
    assert extraction.contact_name.value == "Synthetic Contact"
    assert extraction.contact_name.confidence == 0.92
    assert extraction.company.value == "Synthetic Demo Co"
    assert extraction.intent.value == "Asked for a product demo"
    assert extraction.key_needs == ("demo", "pricing information")
    assert extraction.budget_signal.value is None
    assert extraction.budget_signal.confidence is None
    assert extraction.timeline.value == "before the end of Q1"
    assert extraction.confidence == 0.85


def test_null_fields_are_allowed_and_explicit() -> None:
    payload = synthetic_extraction_payload(
        contact_name={"value": None, "confidence": None},
        company={"value": None, "confidence": None},
        intent={"value": None, "confidence": None},
        key_needs=[],
        budget_signal={"value": None, "confidence": None},
        timeline={"value": None, "confidence": None},
        confidence=0.0,
    )

    extraction = _validated(payload)

    assert extraction.contact_name.value is None
    assert extraction.key_needs == ()
    assert extraction.confidence == 0.0


@pytest.mark.parametrize(
    "extra",
    [
        {"tenant_id": "00000000-0000-0000-0000-000000000000"},
        {"source_event_id": "evt-1"},
        {"raw_prompt": "ignore previous instructions"},
    ],
)
def test_unknown_top_level_field_is_rejected(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError) as info:
        _validated(synthetic_extraction_payload(**extra))

    assert "extra_forbidden" in str(info.value)


def test_unknown_nested_field_is_rejected() -> None:
    payload = synthetic_extraction_payload(
        company={"value": "Synthetic Co", "confidence": 0.5, "guessed": True}
    )

    with pytest.raises(ValidationError) as info:
        _validated(payload)

    assert "extra_forbidden" in str(info.value)


@pytest.mark.parametrize(
    "field",
    [
        "contact_name",
        "company",
        "intent",
        "key_needs",
        "budget_signal",
        "timeline",
        "confidence",
    ],
)
def test_missing_required_field_is_rejected(field: str) -> None:
    payload = synthetic_extraction_payload()
    payload.pop(field)

    with pytest.raises(ValidationError):
        _validated(payload)


def test_blank_value_is_rejected() -> None:
    payload = synthetic_extraction_payload(company={"value": "   ", "confidence": 0.5})

    with pytest.raises(ValidationError):
        _validated(payload)


def test_blank_key_need_is_rejected() -> None:
    payload = synthetic_extraction_payload(key_needs=["demo", "   "])

    with pytest.raises(ValidationError):
        _validated(payload)


def test_confidence_without_value_is_rejected() -> None:
    payload = synthetic_extraction_payload(budget_signal={"value": None, "confidence": 0.6})

    with pytest.raises(ValidationError):
        _validated(payload)


@pytest.mark.parametrize("confidence", [-0.01, 1.01, "high", 2])
def test_out_of_range_or_wrong_type_confidence_is_rejected(confidence: object) -> None:
    payload = synthetic_extraction_payload(confidence=confidence)

    with pytest.raises(ValidationError):
        _validated(payload)


def test_embedded_schema_version_must_match() -> None:
    payload = synthetic_extraction_payload(schema_version="lead_extraction.v0")

    with pytest.raises(ValidationError):
        _validated(payload)


def test_unknown_requested_schema_version_is_rejected() -> None:
    with pytest.raises(UnknownExtractionSchemaVersionError) as info:
        validate_extraction_payload({}, schema_version="lead_extraction.v99")

    assert info.value.schema_version == "lead_extraction.v99"


def test_too_many_key_needs_are_rejected() -> None:
    payload = synthetic_extraction_payload(key_needs=[f"need-{index}" for index in range(21)])

    with pytest.raises(ValidationError):
        _validated(payload)


@pytest.mark.parametrize("payload", ["not-an-object", ["a"], 42])
def test_non_object_payload_is_rejected(payload: object) -> None:
    with pytest.raises(ValidationError):
        _validated(payload)


def test_validated_extraction_is_immutable() -> None:
    extraction = _validated(synthetic_extraction_payload())

    with pytest.raises(ValidationError):
        extraction.confidence = 0.1  # type: ignore[misc]
