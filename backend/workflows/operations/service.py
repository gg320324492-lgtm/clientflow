"""External operation ledger and reconciliation services (CF-034).

Invariants enforced here, not merely documented:

* a side effect cannot be submitted unless a ``prepared`` ledger row exists;
* the same ``(tenant_id, idempotency_key)`` cannot describe two different
  requests (fingerprint conflict);
* a second submission of an already-submitted operation is rejected;
* a timeout becomes ``outcome_unknown``; retry from ``outcome_unknown`` is
  rejected until reconciliation resolves it;
* reconciliation talks to the provider only through the injected port and
  records its verdict in the append-only attempt history;
* every mutation and every reconciliation verdict is tenant-scoped.

The API's reconcile-preview is a dry run: it never calls the provider.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from backend.workflows.operations.errors import (
    DuplicateSubmissionError,
    IdempotencyConflictError,
    InvalidOperationInputError,
    InvalidOperationTransitionError,
    OperationNotFoundError,
    OperationNotReconcilableError,
    ReconciliationConflictError,
    UnsafeRetryError,
)
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
    OperationErrorClass,
)
from backend.workflows.operations.ports import (
    ExternalOperationPort,
    ReconciliationRequest,
    ReconciliationResult,
    ReconciliationVerdict,
)
from backend.workflows.operations.repository import ExternalOperationRepository
from backend.workflows.operations.state_machine import (
    CONFIRMED,
    NEEDS_REVIEW,
    OUTCOME_UNKNOWN,
    PERMANENTLY_FAILED,
    PREPARED,
    RECONCILING,
    RETRYABLE_FAILED,
    SUBMITTED,
    allowed_transitions,
    ensure_transition,
    is_reconcilable,
)

Clock = Callable[[], datetime]

_FINGERPRINT_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_MAX_PROVIDER = 40
_MAX_OPERATION_TYPE = 64
_MAX_IDEMPOTENCY_KEY = 200
_MAX_ERROR_CODE = 64

RECONCILIATION_TARGETS: tuple[ExternalOperationState, ...] = (
    CONFIRMED,
    RETRYABLE_FAILED,
    PERMANENTLY_FAILED,
    NEEDS_REVIEW,
)


def utc_now() -> datetime:
    """Default clock; tests inject a deterministic one."""
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class PrepareResult:
    """Outcome of preparing a ledger row."""

    operation: ExternalOperation
    created: bool


@dataclass(frozen=True, slots=True)
class ReconciliationPreview:
    """Dry-run view of what reconciliation would do. No provider call."""

    operation_id: UUID
    state: ExternalOperationState
    reconcilable: bool
    planned_transitions: tuple[ExternalOperationState, ...]
    blocked_reason: str | None


async def apply_transition(
    repository: ExternalOperationRepository,
    operation: ExternalOperation,
    target: ExternalOperationState,
    clock: Clock,
    *,
    actor: str,
    provider_request_id: str | None = None,
    error_code: str | None = None,
    error_class: OperationErrorClass | None = None,
) -> None:
    """Validate and persist one state change plus its append-only history row.

    The caller must hold a row lock on ``operation`` and commit afterwards.
    """
    ensure_transition(operation.state, target)
    now = clock()
    operation.state = target
    operation.updated_at = now

    if target == SUBMITTED:
        operation.attempt_count += 1
        operation.submitted_at = now
        operation.last_attempt_at = now
        if provider_request_id is not None:
            operation.external_id = provider_request_id
    if target == CONFIRMED:
        operation.completed_at = now
        operation.last_error_code = None
        operation.last_error_class = None
    if target == PERMANENTLY_FAILED:
        operation.completed_at = now
    if target in {OUTCOME_UNKNOWN, RETRYABLE_FAILED, PERMANENTLY_FAILED}:
        operation.last_error_code = error_code or operation.last_error_code
        operation.last_error_class = (
            error_class.value if error_class is not None else operation.last_error_class
        )
        operation.last_attempt_at = now
    if target == NEEDS_REVIEW:
        operation.last_error_code = error_code or operation.last_error_code
        operation.last_error_class = OperationErrorClass.UNKNOWN.value
    if target == PREPARED:
        # A new safe attempt after a definitive transient failure. The original
        # idempotency key is kept: the provider uses it to deduplicate.
        operation.completed_at = None
        operation.last_error_code = None
        operation.last_error_class = None

    sequence = await repository.next_sequence(operation.tenant_id, operation.id)
    await repository.add_attempt(
        ExternalOperationAttempt(
            id=uuid4(),
            tenant_id=operation.tenant_id,
            operation_id=operation.id,
            sequence=sequence,
            state=target,
            provider_request_id=provider_request_id or operation.external_id,
            error_code=error_code,
            error_class=(
                error_class.value
                if error_class is not None
                else (OperationErrorClass.UNKNOWN.value if target == NEEDS_REVIEW else None)
            ),
            actor=actor,
            recorded_at=now,
        )
    )


def _validate_identity(
    *,
    provider: str,
    operation_type: str,
    idempotency_key: str,
    request_fingerprint: str,
) -> None:
    if not provider or len(provider) > _MAX_PROVIDER:
        raise InvalidOperationInputError(f"provider must be 1..{_MAX_PROVIDER} characters.")
    if not operation_type or len(operation_type) > _MAX_OPERATION_TYPE:
        raise InvalidOperationInputError(
            f"operation_type must be 1..{_MAX_OPERATION_TYPE} characters."
        )
    if not idempotency_key.strip() or len(idempotency_key) > _MAX_IDEMPOTENCY_KEY:
        raise InvalidOperationInputError(
            f"idempotency_key must be 1..{_MAX_IDEMPOTENCY_KEY} characters."
        )
    if not _FINGERPRINT_PATTERN.fullmatch(request_fingerprint):
        raise InvalidOperationInputError(
            "request_fingerprint must be a lowercase SHA-256 hex digest."
        )


class OperationLedgerService:
    """Lifecycle service for :class:`ExternalOperation` rows."""

    def __init__(
        self,
        repository: ExternalOperationRepository,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._clock = clock

    def now(self) -> datetime:
        """Expose the injected clock for response metadata."""
        return self._clock()

    async def prepare(
        self,
        tenant_id: UUID,
        *,
        provider: str,
        operation_type: str,
        idempotency_key: str,
        request_fingerprint: str,
        run_id: UUID | None = None,
        step_run_id: UUID | None = None,
        integration_id: UUID | None = None,
        actor: str = "system",
    ) -> PrepareResult:
        """Create the ``prepared`` ledger row, or replay an identical one."""
        _validate_identity(
            provider=provider,
            operation_type=operation_type,
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
        )
        existing = await self._repository.get_by_idempotency_key(
            tenant_id, idempotency_key, for_update=True
        )
        if existing is not None:
            return self._replay(existing, request_fingerprint)

        now = self._clock()
        operation = ExternalOperation(
            id=uuid4(),
            tenant_id=tenant_id,
            run_id=run_id,
            step_run_id=step_run_id,
            integration_id=integration_id,
            provider=provider,
            operation_type=operation_type,
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
            state=PREPARED,
            attempt_count=0,
            created_at=now,
            updated_at=now,
        )
        await self._repository.add(operation)
        await self._repository.add_attempt(
            ExternalOperationAttempt(
                id=uuid4(),
                tenant_id=tenant_id,
                operation_id=operation.id,
                sequence=1,
                state=PREPARED,
                actor=actor,
                recorded_at=now,
            )
        )
        try:
            await self._repository.commit()
        except IntegrityError:
            # A concurrent prepare won the unique-key race. The winner must
            # describe the same request; otherwise the key is being reused.
            await self._repository.rollback()
            winner = await self._repository.get_by_idempotency_key(tenant_id, idempotency_key)
            if winner is None:
                raise
            return self._replay(winner, request_fingerprint)
        return PrepareResult(operation=operation, created=True)

    @staticmethod
    def _replay(operation: ExternalOperation, request_fingerprint: str) -> PrepareResult:
        if operation.request_fingerprint != request_fingerprint:
            raise IdempotencyConflictError(
                "The idempotency key was already used for a different request."
            )
        # Returning the existing row is the safe replay. The caller must not
        # call the provider again unless the state survived as ``prepared``.
        return PrepareResult(operation=operation, created=False)

    async def get(self, tenant_id: UUID, operation_id: UUID) -> ExternalOperation:
        operation = await self._repository.get(tenant_id, operation_id)
        if operation is None:
            raise OperationNotFoundError(operation_id)
        return operation

    async def list_operations(
        self,
        tenant_id: UUID,
        *,
        state: ExternalOperationState | None = None,
        provider: str | None = None,
        limit: int = 50,
    ) -> Sequence[ExternalOperation]:
        if limit < 1 or limit > 200:
            raise InvalidOperationInputError("limit must be between 1 and 200.")
        return await self._repository.list_operations(
            tenant_id, state=state, provider=provider, limit=limit
        )

    async def list_attempts(
        self, tenant_id: UUID, operation_id: UUID
    ) -> Sequence[ExternalOperationAttempt]:
        # Confirm tenant ownership first so a foreign id returns 404, not [].
        await self.get(tenant_id, operation_id)
        return await self._repository.list_attempts(tenant_id, operation_id)

    async def mark_submitted(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        provider_request_id: str | None = None,
        actor: str = "system",
    ) -> ExternalOperation:
        """Record that a provider call is in flight (exactly once per attempt)."""
        operation = await self._lock(tenant_id, operation_id)
        if operation.state in {
            SUBMITTED,
            OUTCOME_UNKNOWN,
            RECONCILING,
            CONFIRMED,
            PERMANENTLY_FAILED,
            NEEDS_REVIEW,
        }:
            raise DuplicateSubmissionError(
                "The operation was already submitted; reconcile it instead of writing again."
            )
        if provider_request_id is not None and len(provider_request_id) > 200:
            raise InvalidOperationInputError("provider_request_id must be at most 200 characters.")
        await apply_transition(
            self._repository,
            operation,
            SUBMITTED,
            self._clock,
            actor=actor,
            provider_request_id=provider_request_id,
        )
        await self._repository.commit()
        return operation

    async def mark_confirmed(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        provider_request_id: str | None = None,
        actor: str = "system",
    ) -> ExternalOperation:
        """Record a confirmed provider side effect."""
        operation = await self._lock(tenant_id, operation_id)
        await apply_transition(
            self._repository,
            operation,
            CONFIRMED,
            self._clock,
            actor=actor,
            provider_request_id=provider_request_id,
        )
        await self._repository.commit()
        return operation

    async def mark_outcome_unknown(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        error_code: str | None = None,
        actor: str = "system",
    ) -> ExternalOperation:
        """Record an ambiguous result (typically a timeout after send)."""
        operation = await self._lock(tenant_id, operation_id)
        _validate_error_code(error_code)
        await apply_transition(
            self._repository,
            operation,
            OUTCOME_UNKNOWN,
            self._clock,
            actor=actor,
            error_code=error_code,
            error_class=OperationErrorClass.UNKNOWN,
        )
        await self._repository.commit()
        return operation

    async def mark_failed(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        error_class: OperationErrorClass,
        error_code: str | None = None,
        actor: str = "system",
    ) -> ExternalOperation:
        """Record a definitive provider failure (transient or permanent)."""
        if error_class == OperationErrorClass.UNKNOWN:
            raise InvalidOperationInputError(
                "UNKNOWN failures must use mark_outcome_unknown or reconciliation."
            )
        _validate_error_code(error_code)
        operation = await self._lock(tenant_id, operation_id)
        target = (
            RETRYABLE_FAILED if error_class == OperationErrorClass.TRANSIENT else PERMANENTLY_FAILED
        )
        await apply_transition(
            self._repository,
            operation,
            target,
            self._clock,
            actor=actor,
            error_code=error_code,
            error_class=error_class,
        )
        await self._repository.commit()
        return operation

    async def prepare_retry(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        actor: str = "system",
    ) -> ExternalOperation:
        """Move a safely-failed operation back to ``prepared`` for one attempt."""
        operation = await self._lock(tenant_id, operation_id)
        if operation.state in {OUTCOME_UNKNOWN, RECONCILING}:
            raise UnsafeRetryError(
                "Reconcile the prior attempt before retrying; its outcome is unknown."
            )
        if operation.state in {
            SUBMITTED,
            CONFIRMED,
            PERMANENTLY_FAILED,
            NEEDS_REVIEW,
        }:
            raise InvalidOperationTransitionError(operation.state, PREPARED)
        if operation.state == PREPARED:
            return operation
        await apply_transition(self._repository, operation, PREPARED, self._clock, actor=actor)
        await self._repository.commit()
        return operation

    async def begin_reconciliation(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        actor: str = "system",
    ) -> ExternalOperation:
        """Move ``outcome_unknown`` to ``reconciling`` before a provider query."""
        operation = await self._lock(tenant_id, operation_id)
        await apply_transition(self._repository, operation, RECONCILING, self._clock, actor=actor)
        await self._repository.commit()
        return operation

    async def mark_needs_review(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        error_code: str | None = None,
        actor: str = "system",
    ) -> ExternalOperation:
        """Park a reconciliation that cannot determine the provider outcome."""
        operation = await self._lock(tenant_id, operation_id)
        _validate_error_code(error_code)
        await apply_transition(
            self._repository,
            operation,
            NEEDS_REVIEW,
            self._clock,
            actor=actor,
            error_code=error_code,
        )
        await self._repository.commit()
        return operation

    def preview_reconciliation(self, operation: ExternalOperation) -> ReconciliationPreview:
        """Describe reconciliation for the operator without calling a provider."""
        if is_reconcilable(operation.state):
            planned = (
                (RECONCILING, *RECONCILIATION_TARGETS)
                if operation.state == OUTCOME_UNKNOWN
                else RECONCILIATION_TARGETS
            )
            return ReconciliationPreview(
                operation_id=operation.id,
                state=operation.state,
                reconcilable=True,
                planned_transitions=planned,
                blocked_reason=None,
            )
        return ReconciliationPreview(
            operation_id=operation.id,
            state=operation.state,
            reconcilable=False,
            planned_transitions=(),
            blocked_reason=(f"State {operation.state.value} does not require reconciliation."),
        )

    async def _lock(self, tenant_id: UUID, operation_id: UUID) -> ExternalOperation:
        operation = await self._repository.get(tenant_id, operation_id, for_update=True)
        if operation is None:
            raise OperationNotFoundError(operation_id)
        return operation


def _validate_error_code(error_code: str | None) -> None:
    if error_code is not None and (not error_code.strip() or len(error_code) > _MAX_ERROR_CODE):
        raise InvalidOperationInputError(f"error_code must be 1..{_MAX_ERROR_CODE} characters.")


class OperationReconciliationService:
    """Resolve ``outcome_unknown`` operations through the injected port."""

    def __init__(
        self,
        repository: ExternalOperationRepository,
        port: ExternalOperationPort,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._port = port
        self._clock = clock

    async def reconcile(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        actor: str = "system",
    ) -> ReconciliationResult:
        """Query the provider and persist the confirmed/failed/review verdict.

        The provider call happens after the ``reconciling`` transition is
        committed, so a crash during the call leaves a durable, resumable row.
        The call itself never writes: the port is read-only by contract.
        """
        operation = await self._repository.get(tenant_id, operation_id, for_update=True)
        if operation is None:
            raise OperationNotFoundError(operation_id)
        if operation.state == RECONCILING:
            pass
        elif operation.state == OUTCOME_UNKNOWN:
            await apply_transition(
                self._repository,
                operation,
                RECONCILING,
                self._clock,
                actor=actor,
            )
        else:
            raise OperationNotReconcilableError(operation.state)

        # Snapshot before committing: the commit expires ORM attributes and an
        # async session would refuse to lazy-load them afterwards.
        request = ReconciliationRequest(
            tenant_id=operation.tenant_id,
            operation_id=operation.id,
            provider=operation.provider,
            operation_type=operation.operation_type,
            idempotency_key=operation.idempotency_key,
            request_fingerprint=operation.request_fingerprint,
            provider_request_id=operation.external_id,
        )
        # Persist the reconciling transition before the network call so a
        # crash leaves a durable, resumable row instead of a rolled-back one.
        await self._repository.commit()

        result = await self._port.reconcile(request)

        operation = await self._repository.get(tenant_id, operation_id, for_update=True)
        if operation is None:
            raise OperationNotFoundError(operation_id)
        if operation.state != RECONCILING:
            raise ReconciliationConflictError(
                "The operation changed state while the provider was queried."
            )

        target, error_class, error_code = _verdict_target(result)
        await apply_transition(
            self._repository,
            operation,
            target,
            self._clock,
            actor=actor,
            provider_request_id=result.provider_request_id,
            error_code=error_code,
            error_class=error_class,
        )
        await self._repository.commit()
        return result


def _verdict_target(
    result: ReconciliationResult,
) -> tuple[ExternalOperationState, OperationErrorClass | None, str | None]:
    match result.verdict:
        case ReconciliationVerdict.CONFIRMED:
            return CONFIRMED, None, None
        case ReconciliationVerdict.NOT_WRITTEN:
            return (
                RETRYABLE_FAILED,
                OperationErrorClass.TRANSIENT,
                result.error_code or "provider_not_written",
            )
        case ReconciliationVerdict.RETRYABLE_FAILURE:
            return (
                RETRYABLE_FAILED,
                OperationErrorClass.TRANSIENT,
                result.error_code or "reconciliation_transient",
            )
        case ReconciliationVerdict.PERMANENT_FAILURE:
            return (
                PERMANENTLY_FAILED,
                OperationErrorClass.PERMANENT,
                result.error_code or "provider_permanent_failure",
            )
        case ReconciliationVerdict.UNKNOWN:
            return (
                NEEDS_REVIEW,
                OperationErrorClass.UNKNOWN,
                result.error_code or "reconciliation_unknown",
            )
        case _:
            raise AssertionError(f"Unhandled reconciliation verdict: {result.verdict}")


__all__ = [
    "OperationLedgerService",
    "OperationReconciliationService",
    "PrepareResult",
    "ReconciliationPreview",
    "allowed_transitions",
    "apply_transition",
]
