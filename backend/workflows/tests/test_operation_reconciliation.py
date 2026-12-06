"""Reconciliation resolves unknown outcomes without a duplicate write."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import UUID

import pytest

from backend.workflows.operations.errors import (
    OperationNotFoundError,
    OperationNotReconcilableError,
)
from backend.workflows.operations.models import ExternalOperationState
from backend.workflows.operations.ports import (
    OperationSubmissionRequest,
    OperationSubmissionResult,
    ReconciliationRequest,
    ReconciliationResult,
    ReconciliationVerdict,
)
from backend.workflows.operations.service import (
    OperationLedgerService,
    OperationReconciliationService,
)
from backend.workflows.tests.fakes import FakeOperationRepository

BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TENANT = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT = UUID("22222222-2222-4222-8222-222222222222")


def fingerprint() -> str:
    return hashlib.sha256(b"request").hexdigest()


class FakePort:
    """Read-only provider double. ``submit`` exists only to prove it is unused."""

    def __init__(
        self,
        result: ReconciliationResult | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self.result = result or ReconciliationResult(
            verdict=ReconciliationVerdict.CONFIRMED,
            provider_request_id="provider-req-1",
        )
        self.error = error
        self.reconcile_calls: list[ReconciliationRequest] = []
        self.submit_calls: list[OperationSubmissionRequest] = []

    async def submit(self, request: OperationSubmissionRequest) -> OperationSubmissionResult:
        self.submit_calls.append(request)
        raise AssertionError("reconciliation must never resubmit a write")

    async def reconcile(self, request: ReconciliationRequest) -> ReconciliationResult:
        self.reconcile_calls.append(request)
        if self.error is not None:
            raise self.error
        return self.result


def build_services(
    *,
    result: ReconciliationResult | None = None,
    error: BaseException | None = None,
) -> tuple[
    OperationLedgerService,
    OperationReconciliationService,
    FakeOperationRepository,
    FakePort,
]:
    repository = FakeOperationRepository()

    def clock() -> datetime:
        return BASE_TIME

    ledger = OperationLedgerService(repository, clock=clock)
    port = FakePort(result, error=error)
    reconciliation = OperationReconciliationService(repository, port, clock=clock)
    return ledger, reconciliation, repository, port


async def unknown_operation(ledger: OperationLedgerService) -> UUID:
    prepared = await ledger.prepare(
        TENANT,
        provider="synthetic",
        operation_type="upsert_contact",
        idempotency_key="op-key-1",
        request_fingerprint=fingerprint(),
    )
    operation_id = prepared.operation.id
    await ledger.mark_submitted(TENANT, operation_id, provider_request_id="provider-req-1")
    await ledger.mark_outcome_unknown(TENANT, operation_id, error_code="provider_timeout")
    return operation_id


@pytest.mark.parametrize(
    ("verdict", "expected_state", "error_class"),
    [
        (
            ReconciliationVerdict.CONFIRMED,
            ExternalOperationState.CONFIRMED,
            None,
        ),
        (
            ReconciliationVerdict.NOT_WRITTEN,
            ExternalOperationState.RETRYABLE_FAILED,
            "transient",
        ),
        (
            ReconciliationVerdict.RETRYABLE_FAILURE,
            ExternalOperationState.RETRYABLE_FAILED,
            "transient",
        ),
        (
            ReconciliationVerdict.PERMANENT_FAILURE,
            ExternalOperationState.PERMANENTLY_FAILED,
            "permanent",
        ),
        (
            ReconciliationVerdict.UNKNOWN,
            ExternalOperationState.NEEDS_REVIEW,
            "unknown",
        ),
    ],
)
async def test_verdicts_map_to_the_specified_states(
    verdict: ReconciliationVerdict,
    expected_state: ExternalOperationState,
    error_class: str | None,
) -> None:
    ledger, reconciliation, repository, port = build_services(
        result=ReconciliationResult(verdict=verdict, error_code="provider_says_so")
    )
    operation_id = await unknown_operation(ledger)

    await reconciliation.reconcile(TENANT, operation_id)

    operation = await ledger.get(TENANT, operation_id)
    assert operation.state is expected_state
    assert operation.last_error_class == error_class
    assert len(port.reconcile_calls) == 1
    assert port.submit_calls == []

    attempts = await ledger.list_attempts(TENANT, operation_id)
    assert [item.state for item in attempts] == [
        ExternalOperationState.PREPARED,
        ExternalOperationState.SUBMITTED,
        ExternalOperationState.OUTCOME_UNKNOWN,
        ExternalOperationState.RECONCILING,
        expected_state,
    ]
    assert repository.commits >= 2


async def test_confirmed_reconciliation_never_writes_again() -> None:
    ledger, reconciliation, _, port = build_services()
    operation_id = await unknown_operation(ledger)
    await reconciliation.reconcile(TENANT, operation_id)

    with pytest.raises(OperationNotReconcilableError):
        await reconciliation.reconcile(TENANT, operation_id)
    assert len(port.reconcile_calls) == 1


async def test_reconciliation_can_resume_from_reconciling() -> None:
    ledger, reconciliation, _, _ = build_services()
    operation_id = await unknown_operation(ledger)
    await ledger.begin_reconciliation(TENANT, operation_id)

    await reconciliation.reconcile(TENANT, operation_id)

    operation = await ledger.get(TENANT, operation_id)
    assert operation.state is ExternalOperationState.CONFIRMED


async def test_not_written_enables_a_safe_new_attempt() -> None:
    ledger, reconciliation, _, _ = build_services(
        result=ReconciliationResult(verdict=ReconciliationVerdict.NOT_WRITTEN)
    )
    operation_id = await unknown_operation(ledger)
    await reconciliation.reconcile(TENANT, operation_id)

    operation = await ledger.prepare_retry(TENANT, operation_id)
    assert operation.state is ExternalOperationState.PREPARED

    operation = await ledger.mark_submitted(
        TENANT, operation_id, provider_request_id="provider-req-2"
    )
    assert operation.attempt_count == 2


async def test_provider_failure_keeps_reconciling_for_a_later_retry() -> None:
    ledger, reconciliation, _, _ = build_services(error=TimeoutError("lookup timeout"))
    operation_id = await unknown_operation(ledger)

    with pytest.raises(TimeoutError):
        await reconciliation.reconcile(TENANT, operation_id)

    operation = await ledger.get(TENANT, operation_id)
    assert operation.state is ExternalOperationState.RECONCILING


async def test_reconciliation_requires_an_unknown_outcome() -> None:
    ledger, reconciliation, _, port = build_services()
    prepared = await ledger.prepare(
        TENANT,
        provider="synthetic",
        operation_type="upsert_contact",
        idempotency_key="op-key-2",
        request_fingerprint=fingerprint(),
    )

    with pytest.raises(OperationNotReconcilableError):
        await reconciliation.reconcile(TENANT, prepared.operation.id)
    assert port.reconcile_calls == []


async def test_reconciliation_is_tenant_scoped() -> None:
    ledger, reconciliation, _, port = build_services()
    operation_id = await unknown_operation(ledger)

    with pytest.raises(OperationNotFoundError):
        await reconciliation.reconcile(OTHER_TENANT, operation_id)
    assert port.reconcile_calls == []


async def test_request_carries_only_opaque_identity_not_a_payload() -> None:
    ledger, reconciliation, _, port = build_services()
    operation_id = await unknown_operation(ledger)
    await reconciliation.reconcile(TENANT, operation_id)

    request = port.reconcile_calls[0]
    assert request.provider_request_id == "provider-req-1"
    assert request.idempotency_key == "op-key-1"
    assert request.request_fingerprint == fingerprint()
    # The dataclass has no field that could carry a raw provider payload.
    assert set(ReconciliationRequest.__dataclass_fields__) == {
        "tenant_id",
        "operation_id",
        "provider",
        "operation_type",
        "idempotency_key",
        "request_fingerprint",
        "provider_request_id",
    }
