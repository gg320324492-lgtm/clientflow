"""Unit tests for DSR identifier handling and the OD-29 erasure hash.

These do not touch a database: the salt contract and subject normalization are
pure functions and are the two places where a mistake would be a privacy bug.
"""

from __future__ import annotations

import hashlib
import hmac

import pytest

from backend.dsr import service
from backend.dsr.erasure import (
    HASH_PREFIX,
    SuppressionSaltMissingError,
    lookup_identifiers,
    salted_identifier,
)
from backend.dsr.models import DsrSubjectType

SALT = "unit-test-salt-0123456789"


def test_email_subject_is_trimmed_and_casefolded() -> None:
    subject = service.normalize_subject(DsrSubjectType.EMAIL, "  Alice@Example.TEST ")
    assert subject.value == "alice@example.test"
    assert subject.digest == hashlib.sha256(f"email:{subject.value}".encode()).hexdigest()


def test_phone_subject_removes_separators_and_keeps_plus() -> None:
    assert (
        service.normalize_subject(DsrSubjectType.PHONE, "+33 (1) 23-45-67-89").value
        == "+33123456789"
    )
    assert service.normalize_subject(DsrSubjectType.PHONE, "0033 123 456 789").value == (
        "+33123456789"
    )


@pytest.mark.parametrize("value", ["", "   ", "abc", "123", "+1234567890123456"])
def test_invalid_subjects_are_rejected(value: str) -> None:
    with pytest.raises(service.DsrValidationError):
        service.normalize_subject(DsrSubjectType.PHONE, value)


def test_subject_masking_never_returns_the_full_value() -> None:
    assert service.mask_subject(DsrSubjectType.EMAIL, "alice@example.test") == "a***@e***"
    assert service.mask_subject(DsrSubjectType.PHONE, "+33123456789") == "***6789"
    assert service.mask_subject(DsrSubjectType.PHONE, "1234") == "***"


def test_salted_identifier_is_an_hmac_of_the_normalized_value() -> None:
    value = "alice@example.test"
    result = salted_identifier(value, salt=SALT)
    expected = hmac.new(SALT.encode(), value.encode(), hashlib.sha256).hexdigest()
    assert result == f"{HASH_PREFIX}{expected}"
    assert value not in result


def test_missing_salt_fails_closed_instead_of_using_plaintext(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DSR_SUPPRESSION_SALT", raising=False)
    with pytest.raises(SuppressionSaltMissingError):
        salted_identifier("alice@example.test", salt=None)
    with pytest.raises(SuppressionSaltMissingError):
        salted_identifier("alice@example.test", salt="short")


def test_lookup_includes_the_salted_form_only_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DSR_SUPPRESSION_SALT", raising=False)
    assert lookup_identifiers("alice@example.test") == ("alice@example.test",)

    monkeypatch.setenv("DSR_SUPPRESSION_SALT", SALT)
    candidates = lookup_identifiers("alice@example.test")
    assert candidates[0] == "alice@example.test"
    assert candidates[1] == salted_identifier("alice@example.test", salt=SALT)
