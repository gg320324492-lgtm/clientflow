"""Deterministic, bounded lead summaries (CF-051).

A summary is derived **only** from the validated :class:`LeadExtractionV1`
values. It never contains prompt text, provider output or raw customer text
that the model did not extract: the extraction result is the single source.

The output is a plain function of the extraction, so the same extraction
always yields the same summary. That keeps the value reproducible and makes
the persisted row auditable without storing the source conversation.

The hard length bound is part of the contract. A long ``key_needs`` list or a
verbose field value is truncated with an ellipsis rather than allowed to grow
the summary unbounded.
"""

from __future__ import annotations

from backend.leads.qualification.schema import ExtractedField, LeadExtractionV1

LEAD_SUMMARY_VERSION = "lead_summary.v1"
"""Version of the summary strategy, persisted beside every summary."""

SUMMARY_MAX_LENGTH = 500
"""Hard upper bound on the summary length, in characters."""

_ELLIPSIS = "…"


def _bounded(text: str, max_length: int = SUMMARY_MAX_LENGTH) -> str:
    """Clamp ``text`` to ``max_length``, ending with an ellipsis when cut."""
    if len(text) <= max_length:
        return text
    return text[: max_length - 1] + _ELLIPSIS


def _field_value(field: ExtractedField) -> str | None:
    """Return a stripped extracted value, or ``None`` when unsupported."""
    if field.value is None:
        return None
    value = field.value.strip()
    return value or None


def build_lead_summary(extraction: LeadExtractionV1) -> str:
    """Render one readable summary from an already-validated extraction.

    Empty optional fields are omitted instead of being rendered as
    "unknown"; only the overall confidence is always present because it is a
    required extraction property.
    """
    contact_name = _field_value(extraction.contact_name)
    company = _field_value(extraction.company)

    if contact_name and company:
        subject = f"{contact_name}（{company}）"
    elif contact_name:
        subject = contact_name
    elif company:
        subject = company
    else:
        subject = "该线索"

    sentences: list[str] = []

    intent = _field_value(extraction.intent)
    if intent:
        sentences.append(f"{subject}的意向是{intent}")
    else:
        sentences.append(f"{subject}未给出明确意向")

    key_needs = [need.strip() for need in extraction.key_needs if need.strip()]
    if key_needs:
        sentences.append("关键需求：" + "、".join(key_needs))

    budget_signal = _field_value(extraction.budget_signal)
    if budget_signal:
        sentences.append(f"预算信号：{budget_signal}")

    timeline = _field_value(extraction.timeline)
    if timeline:
        sentences.append(f"时间线：{timeline}")

    sentences.append(f"整体置信度 {extraction.confidence:.2f}")

    return _bounded("；".join(sentences) + "。")
