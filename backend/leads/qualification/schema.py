"""Versioned structured output schema for lead extraction (CF-050).

The model's output is untrusted. Every payload is parsed through a Pydantic
model with ``extra="forbid"``, so a malformed or unknown field is rejected
instead of being silently dropped. A field the model cannot support is an
explicit ``null``; blank strings and a confidence without a value are
rejected, so "not found" can never be dressed up as a finding.

Schema versions are explicit strings. Adding a field or changing a meaning
requires a new version and a new model class; the mapping in
:data:`EXTRACTION_SCHEMAS` is the single switchboard the gateway validates
against.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Final, Literal, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

EXTRACTION_SCHEMA_V1: Final = "lead_extraction.v1"
"""Version string recorded with every extraction result and audit entry."""

MAX_FIELD_TEXT_LENGTH = 1_000
MAX_KEY_NEEDS = 20
MAX_KEY_NEED_LENGTH = 300

_FIELD_TEXT = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_FIELD_TEXT_LENGTH,
    ),
]
_KEY_NEED_TEXT = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_KEY_NEED_LENGTH,
    ),
]
_CONFIDENCE = Annotated[float, Field(ge=0.0, le=1.0)]


class _StrictModel(BaseModel):
    """Reject unknown fields and freeze the instance once validated."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ExtractedField(_StrictModel):
    """One optional extracted value with the model's own confidence.

    ``value is None`` means the model found no supporting text. It must not
    supply a placeholder value. ``confidence`` must be null whenever the value
    is null: an "unknown" field must not carry a score that downstream
    confidence routing (CF-053) could read as a real finding.
    """

    value: _FIELD_TEXT | None = None
    confidence: _CONFIDENCE | None = None

    @model_validator(mode="after")
    def _confidence_requires_value(self) -> ExtractedField:
        if self.value is None and self.confidence is not None:
            raise ValueError("confidence must be null when value is null")
        return self


class LeadExtractionV1(_StrictModel):
    """The v1 lead-extraction contract.

    Every property is required in the payload: a missing key is malformed, not
    an empty value. ``confidence`` is the model's overall confidence in the
    whole extraction and drives CF-053 routing.
    """

    schema_version: Literal["lead_extraction.v1"]
    contact_name: ExtractedField
    company: ExtractedField
    intent: ExtractedField
    key_needs: Annotated[tuple[_KEY_NEED_TEXT, ...], Field(max_length=MAX_KEY_NEEDS)]
    budget_signal: ExtractedField
    timeline: ExtractedField
    confidence: _CONFIDENCE


EXTRACTION_SCHEMAS: Mapping[str, type[BaseModel]] = MappingProxyType(
    {
        EXTRACTION_SCHEMA_V1: LeadExtractionV1,
    }
)
"""Version string to validating model. A new schema version adds one entry."""

SUPPORTED_EXTRACTION_SCHEMA_VERSIONS: frozenset[str] = frozenset(EXTRACTION_SCHEMAS)


class UnknownExtractionSchemaVersionError(ValueError):
    """The caller asked for a schema version this build does not know."""

    def __init__(self, schema_version: str) -> None:
        super().__init__(f"unsupported extraction schema version: {schema_version!r}")
        self.schema_version = schema_version


def validate_extraction_payload(
    payload: object,
    *,
    schema_version: str,
) -> LeadExtractionV1:
    """Parse a raw provider payload against a versioned schema.

    Raises :class:`UnknownExtractionSchemaVersionError` for a version this
    build does not know, and :class:`pydantic.ValidationError` when the
    payload does not match -- unknown fields, wrong types, missing required
    keys, a blank value, an out-of-range confidence, or an embedded
    ``schema_version`` that disagrees with the requested one.

    The returned model is frozen. Only v1 exists today; a future version gets
    its own class and a branch here so the return type stays exact.
    """

    model = EXTRACTION_SCHEMAS.get(schema_version)
    if model is None:
        raise UnknownExtractionSchemaVersionError(schema_version)
    validated = model.model_validate(payload)
    return cast(LeadExtractionV1, validated)
