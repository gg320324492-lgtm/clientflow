"""Redaction and safe-error contracts for CF-045.

These tests are deliberately adversarial: a stored summary must never leak a
credential, auth header, email or phone number, and an error code must never
carry a raw provider body into the activity API.
"""

from __future__ import annotations

from backend.workflows.observability.errors import summarize_error
from backend.workflows.observability.redaction import redact_mapping, redact_text


def test_redaction_removes_credentials_and_pii_by_key() -> None:
    summary = {
        "lead_ref": "lead-1",
        "Authorization": "Bearer abcdefgh12345678",
        "access_token": "abc123",
        "password": "hunter2",
        "email": "person@example.com",
        "phone_number": "+1 (555) 123-4567",
        "first_name": "Ada",
        "nested": {"api_key": "key-value", "template_ref": "tpl-1"},
    }

    redacted = redact_mapping(summary)

    assert redacted is not None
    assert redacted["lead_ref"] == "lead-1"
    assert redacted["Authorization"] == "[redacted]"
    assert redacted["access_token"] == "[redacted]"
    assert redacted["password"] == "[redacted]"
    assert redacted["email"] == "[redacted]"
    assert redacted["phone_number"] == "[redacted]"
    assert redacted["first_name"] == "[redacted]"
    nested = redacted["nested"]
    assert isinstance(nested, dict)
    assert nested["api_key"] == "[redacted]"
    assert nested["template_ref"] == "tpl-1"


def test_redaction_scans_values_and_bounds_length() -> None:
    text = (
        "contact person@example.com or +1 555 123 4567 "
        "with Bearer abcdefgh12345678 and abc123abc123abc123abc123abc123abc123"
    )

    redacted = redact_text(text)

    assert "person@example.com" not in redacted
    assert "555 123 4567" not in redacted
    assert "abcdefgh12345678" not in redacted
    assert redacted.count("[redacted") >= 4

    bounded = redact_text("x" * 900)
    assert len(bounded) <= 500 + len("…[truncated]")
    assert bounded.endswith("…[truncated]")


def test_redaction_keeps_dates_and_short_ids() -> None:
    assert redact_text("2026-12-06") == "2026-12-06"
    assert redact_text("lead-1") == "lead-1"


def test_redaction_bounds_nesting_and_list_size() -> None:
    nested: dict[str, object] = {"value": "ok"}
    for _ in range(10):
        nested = {"nested": nested}

    redacted = redact_mapping(nested)

    assert redacted is not None
    assert "[redacted]" in str(redacted)

    long_list = {"items": list(range(100))}
    redacted_list = redact_mapping(long_list)
    assert redacted_list is not None
    assert len(redacted_list["items"]) == 50  # type: ignore[arg-type]


def test_safe_error_maps_known_codes_without_provider_detail() -> None:
    timeout = summarize_error("provider_timeout")
    assert timeout is not None
    assert timeout.code == "provider_timeout"
    assert timeout.category == "unknown"
    assert "deadline" in timeout.message

    rejected = summarize_error("rejected")
    assert rejected is not None
    assert rejected.category == "permanent"

    class_only = summarize_error(None, "transient")
    assert class_only is not None
    assert class_only.code == "transient"
    assert class_only.category == "transient"

    assert summarize_error(None) is None


def test_safe_error_rejects_unsafe_error_codes() -> None:
    leaked = summarize_error("raw provider body: <html>secret</html>")
    assert leaked is not None
    assert leaked.code == "unknown_error"
    assert "html" not in leaked.message
    assert "secret" not in leaked.code
