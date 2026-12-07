"""Contract shapes, taxonomy and boundary rules for CF-030."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.integrations.contracts import (
    CanonicalContact,
    ConnectionStatus,
    ConnectionTestResult,
    ContactMatchCriteria,
    ContactMatchStatus,
    ContactRecord,
    ContactSearchResult,
    CrmAdapterError,
    CrmAdapterPort,
    CrmAmbiguousMatchError,
    CrmAuthError,
    CrmErrorCategory,
    CrmMappingError,
    CrmNotFoundError,
    CrmOutcomeUnknownError,
    CrmPermanentError,
    CrmRateLimitError,
    CrmTransientError,
    CrmWebhookEventType,
    NormalizedWebhookEvent,
)
from backend.integrations.mock import MockCrmAdapter

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACTS_DIR = REPO_ROOT / "backend" / "integrations" / "contracts"

ERROR_CASES: tuple[tuple[type[CrmAdapterError], CrmErrorCategory, bool], ...] = (
    (CrmAuthError, CrmErrorCategory.AUTH, False),
    (CrmRateLimitError, CrmErrorCategory.RATE_LIMIT, True),
    (CrmNotFoundError, CrmErrorCategory.NOT_FOUND, False),
    (CrmMappingError, CrmErrorCategory.MAPPING_INVALID, False),
    (CrmAmbiguousMatchError, CrmErrorCategory.AMBIGUOUS_MATCH, False),
    (CrmTransientError, CrmErrorCategory.TRANSIENT, True),
    (CrmPermanentError, CrmErrorCategory.PERMANENT, False),
    (CrmOutcomeUnknownError, CrmErrorCategory.OUTCOME_UNKNOWN, False),
)


def test_mock_adapter_implements_the_port() -> None:
    adapter: CrmAdapterPort = MockCrmAdapter()
    assert adapter.adapter_name == "mock-crm"


@pytest.mark.parametrize(("error_type", "category", "retryable"), ERROR_CASES)
def test_error_taxonomy_is_neutral_and_stable(
    error_type: type[CrmAdapterError],
    category: CrmErrorCategory,
    retryable: bool,
) -> None:
    error = error_type("safe operator message")

    assert isinstance(error, CrmAdapterError)
    assert error.category is category
    assert error.retryable is retryable
    details = error.as_details()
    assert details == {
        "category": category.value,
        "retryable": retryable,
        "message": "safe operator message",
    }
    serialized = json.dumps(details)
    for vendor_marker in ("highlevel", "hubspot", "salesforce", "pipedrive"):
        assert vendor_marker not in serialized.casefold()


def test_rate_limit_error_carries_a_retry_delay() -> None:
    error = CrmRateLimitError("slow down", retry_after_seconds=30)
    assert error.as_details()["retry_after_seconds"] == 30


def test_outcome_unknown_is_never_auto_retried() -> None:
    """A possibly-applied write must be reconciled, not retried blindly."""
    error = CrmOutcomeUnknownError("write result could not be confirmed")
    assert error.category is CrmErrorCategory.OUTCOME_UNKNOWN
    assert error.retryable is False


def test_contact_match_requires_a_strong_identifier() -> None:
    with pytest.raises(ValueError, match="email, phone or external_id"):
        ContactMatchCriteria(full_name="Only A Name")


def test_found_requires_exactly_one_match() -> None:
    record = ContactRecord(external_id="mock-1", full_name="Synthetic One")
    with pytest.raises(ValueError, match="exactly one"):
        ContactSearchResult(status=ContactMatchStatus.FOUND)
    with pytest.raises(ValueError, match="exactly one"):
        ContactSearchResult(
            status=ContactMatchStatus.FOUND,
            matches=(record, ContactRecord(external_id="mock-2", full_name="Synthetic Two")),
        )


def test_ambiguous_requires_two_matches() -> None:
    with pytest.raises(ValueError, match="at least two"):
        ContactSearchResult(
            status=ContactMatchStatus.AMBIGUOUS,
            matches=(ContactRecord(external_id="mock-1", full_name="Synthetic One"),),
        )


def test_connection_result_requires_aware_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        ConnectionTestResult(
            status=ConnectionStatus.CONNECTED,
            checked_at=datetime(2026, 12, 6, 12, 0),
        )


def test_pipeline_webhook_requires_pipeline_and_stage() -> None:
    with pytest.raises(ValueError, match="PIPELINE_CHANGED"):
        NormalizedWebhookEvent(
            event_id="evt-1",
            event_type=CrmWebhookEventType.PIPELINE_CHANGED,
            occurred_at=datetime(2026, 12, 6, tzinfo=UTC),
            external_account_id="mock-account",
            external_contact_id="mock-contact",
        )


def test_canonical_contact_has_no_free_form_provider_bag() -> None:
    contact = CanonicalContact(full_name="Synthetic One")
    assert set(contact.__dataclass_fields__) == {
        "full_name",
        "email",
        "phone",
        "company",
        "external_id",
        "source",
        "custom_fields",
    }


def test_contracts_package_does_not_import_the_mock() -> None:
    """A fresh interpreter proves the dependency arrow points one way."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import backend.integrations.contracts; "
            "print('backend.integrations.mock' in sys.modules)",
        ],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "False"


def test_contract_sources_name_no_vendor() -> None:
    forbidden = ("highlevel", "hubspot", "salesforce", "pipedrive", "customfields", "locationid")
    for path in CONTRACTS_DIR.rglob("*.py"):
        source = path.read_text(encoding="utf-8").casefold()
        for marker in forbidden:
            assert marker not in source, f"{path} leaks provider term {marker!r}"
