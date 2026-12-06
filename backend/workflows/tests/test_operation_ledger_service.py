"""Ledger lifecycle invariants (CF-034)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.workflows.operations.errors import (
    DuplicateSubmissionError,
    IdempotencyConflictError,
    InvalidOperationInputError,
    InvalidOperationTransitionError,
    OperationNotFoundError,
    UnsafeRetryError,
)
from backend.workflows.operations.models import (
    ExternalOperationState,
    OperationErrorClass,
)
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.tests.fakes import FakeOperationRepository

BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TENANT = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT = UUID("22222222-2222-4222-8222-222222222222")


def fingerprint(value: str = "request") -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def build_service() -> tuple[OperationLedgerService, FakeOperationRepository]:
    repository = FakeOperationRepository()

    def clock() -> datetime:
        return BASE_TIME

    return OperationLedgerService(repository, clock=clock), repository


async def prepare(
    service: OperationLedgerService,
    *,
    tenant_id: UUID = TENANT,
    key: str = "op-key-1",
    request_fingerprint: str | None = None,
) -> UUID:
    result = await service.prepare(
        tenant_id,
        provider="synthetic",
        operation_type="upsert_contact",
        idempotency_key=key,
        request_fingerprint=request_fingerprint or fingerprint(),
    )
    return result.operation.id


async def to_submitted(service: OperationLedgerService, operation_id: UUID) -> None:
    await service.mark_submitted(TENANT, operation_id, provider_request_id="provider-req-1")


async def test_prepare_creates_prepared_row_and_first_history_entry() -> None:
    service, repository = build_service()
    operation_id = await prepare(service)

    operation = await service.get(TENANT, operation_id)
    assert operation.state is ExternalOperationState.PREPARED
    assert operation.attempt_count == 0
    assert repository.commits == 1

    attempts = await service.list_attempts(TENANT, operation_id)
    assert [(item.sequence, item.state) for item in attempts] == [
        (1, ExternalOperationState.PREPARED)
    ]


async def test_prepare_replays_identical_request_without_a_second_row() -> None:
    service, repository = build_service()
    first = await service.prepare(
        TENANT,
        provider="synthetic",
        operation_type="upsert_contact",
        idempotency_key="op-key-1",
        request_fingerprint=fingerprint(),
    )
    second = await service.prepare(
        TENANT,
        provider="synthetic",
        operation_type="upsert_contact",
        idempotency_key="op-key-1",
        request_fingerprint=fingerprint(),
    )

    assert first.created is True
    assert second.created is False
    assert second.operation.id == first.operation.id
    assert len(repository.operations) == 1


async def test_same_key_with_different_fingerprint_is_a_conflict() -> None:
    service, repository = build_service()
    await prepare(service, request_fingerprint=fingerprint("one"))

    with pytest.raises(IdempotencyConflictError):
        await prepare(service, request_fingerprint=fingerprint("two"))
    assert len(repository.operations) == 1


async def test_same_key_is_allowed_for_a_different_tenant() -> None:
    service, repository = build_service()
    await prepare(service, tenant_id=TENANT)
    await prepare(service, tenant_id=OTHER_TENANT)
    assert len(repository.operations) == 2


async def test_submission_records_provider_request_id_and_attempt_count() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)

    operation = await service.mark_submitted(
        TENANT, operation_id, provider_request_id="hl-request-42"
    )

    assert operation.state is ExternalOperationState.SUBMITTED
    assert operation.attempt_count == 1
    assert operation.external_id == "hl-request-42"
    assert operation.submitted_at == BASE_TIME
    attempts = await service.list_attempts(TENANT, operation_id)
    assert [item.state for item in attempts] == [
        ExternalOperationState.PREPARED,
        ExternalOperationState.SUBMITTED,
    ]


async def test_duplicate_submission_is_rejected() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)
    await to_submitted(service, operation_id)

    with pytest.raises(DuplicateSubmissionError):
        await service.mark_submitted(TENANT, operation_id)
    operation = await service.get(TENANT, operation_id)
    assert operation.attempt_count == 1


async def test_timeout_becomes_outcome_unknown_and_blocks_retry() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)
    await to_submitted(service, operation_id)

    operation = await service.mark_outcome_unknown(
        TENANT, operation_id, error_code="provider_timeout"
    )
    assert operation.state is ExternalOperationState.OUTCOME_UNKNOWN
    assert operation.last_error_class == "unknown"

    with pytest.raises(UnsafeRetryError):
        await service.prepare_retry(TENANT, operation_id)
    with pytest.raises(DuplicateSubmissionError):
        await service.mark_submitted(TENANT, operation_id)


async def test_transient_failure_can_be_retried_as_a_new_safe_attempt() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)
    await to_submitted(service, operation_id)

    failed = await service.mark_failed(
        TENANT,
        operation_id,
        error_class=OperationErrorClass.TRANSIENT,
        error_code="provider_503",
    )
    assert failed.state is ExternalOperationState.RETRYABLE_FAILED

    retried = await service.prepare_retry(TENANT, operation_id)
    assert retried.state is ExternalOperationState.PREPARED
    assert retried.last_error_code is None

    submitted = await service.mark_submitted(
        TENANT, operation_id, provider_request_id="provider-req-2"
    )
    assert submitted.attempt_count == 2
    assert submitted.state is ExternalOperationState.SUBMITTED
    attempts = await service.list_attempts(TENANT, operation_id)
    assert [item.sequence for item in attempts] == [1, 2, 3, 4, 5]


async def test_permanent_failure_is_terminal() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)
    await to_submitted(service, operation_id)

    operation = await service.mark_failed(
        TENANT,
        operation_id,
        error_class=OperationErrorClass.PERMANENT,
        error_code="validation_failed",
    )
    assert operation.state is ExternalOperationState.PERMANENTLY_FAILED
    assert operation.completed_at == BASE_TIME
    with pytest.raises(InvalidOperationTransitionError):
        await service.prepare_retry(TENANT, operation_id)


async def test_mark_failed_rejects_unknown_classification() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)
    await to_submitted(service, operation_id)

    with pytest.raises(InvalidOperationInputError):
        await service.mark_failed(TENANT, operation_id, error_class=OperationErrorClass.UNKNOWN)


async def test_confirmed_is_terminal_and_blocks_duplicate_submission() -> None:
    service, _ = build_service()
    operation_id = await prepare(service)
    await to_submitted(service, operation_id)
    await service.mark_confirmed(TENANT, operation_id)

    with pytest.raises(DuplicateSubmissionError):
        await service.mark_submitted(TENANT, operation_id)
    with pytest.raises(InvalidOperationTransitionError):
        await service.prepare_retry(TENANT, operation_id)


async def test_operations_are_invisible_across_tenants() -> None:
    service, _ = build_service()
    operation_id = await prepare(service, tenant_id=TENANT)

    with pytest.raises(OperationNotFoundError):
        await service.get(OTHER_TENANT, operation_id)
    with pytest.raises(OperationNotFoundError):
        await service.mark_submitted(OTHER_TENANT, operation_id)
    assert await service.list_operations(OTHER_TENANT) == []


async def test_invalid_input_is_rejected_before_persistence() -> None:
    service, repository = build_service()
    with pytest.raises(InvalidOperationInputError):
        await service.prepare(
            TENANT,
            provider="",
            operation_type="upsert_contact",
            idempotency_key="key",
            request_fingerprint=fingerprint(),
        )
    with pytest.raises(InvalidOperationInputError):
        await service.prepare(
            TENANT,
            provider="synthetic",
            operation_type="upsert_contact",
            idempotency_key="key",
            request_fingerprint="not-a-sha256",
        )
    assert repository.operations == []


async def test_list_filters_by_state_and_provider() -> None:
    service, _ = build_service()
    first = await prepare(service, key="key-1")
    await prepare(service, key="key-2")
    await to_submitted(service, first)

    submitted = await service.list_operations(TENANT, state=ExternalOperationState.SUBMITTED)
    assert [item.id for item in submitted] == [first]
    assert await service.list_operations(TENANT, provider="other") == []


async def test_preview_is_read_only_and_reports_plans() -> None:
    service, repository = build_service()
    operation_id = await prepare(service)
    operation = await service.get(TENANT, operation_id)

    preview = service.preview_reconciliation(operation)
    assert preview.reconcilable is False
    assert preview.planned_transitions == ()
    assert "does not require reconciliation" in (preview.blocked_reason or "")

    await to_submitted(service, operation_id)
    await service.mark_outcome_unknown(TENANT, operation_id)
    operation = await service.get(TENANT, operation_id)
    commits_before = repository.commits

    preview = service.preview_reconciliation(operation)
    assert preview.reconcilable is True
    assert preview.planned_transitions[0] is ExternalOperationState.RECONCILING
    assert repository.commits == commits_before
    assert operation.state is ExternalOperationState.OUTCOME_UNKNOWN


async def test_unknown_operation_id_is_not_found() -> None:
    service, _ = build_service()
    with pytest.raises(OperationNotFoundError):
        await service.get(TENANT, uuid4())
