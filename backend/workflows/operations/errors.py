"""Expected ledger failures, each mapped to an HTTP status by the API layer."""

from __future__ import annotations

from backend.workflows.operations.models import ExternalOperationState


class OperationLedgerError(Exception):
    """Base class for expected operation-ledger failures."""

    status_code = 400
    code = "operation_ledger_error"


class InvalidOperationInputError(OperationLedgerError):
    """A caller supplied an empty or malformed ledger field."""

    status_code = 422
    code = "operation_input_invalid"


class OperationNotFoundError(OperationLedgerError):
    """No operation with that id belongs to the caller's tenant."""

    status_code = 404
    code = "operation_not_found"

    def __init__(self, operation_id: object) -> None:
        super().__init__(f"Operation {operation_id} was not found.")
        self.operation_id = operation_id


class IdempotencyConflictError(OperationLedgerError):
    """An idempotency key was reused with a different request fingerprint."""

    status_code = 409
    code = "idempotency_conflict"


class InvalidOperationTransitionError(OperationLedgerError):
    """The requested state change is not part of the V0.2.1 state machine."""

    status_code = 409
    code = "invalid_operation_transition"

    def __init__(self, current: ExternalOperationState, target: ExternalOperationState) -> None:
        super().__init__(f"Operation cannot move from {current.value} to {target.value}.")
        self.current = current
        self.target = target


class DuplicateSubmissionError(OperationLedgerError):
    """The operation was already submitted; a second write is unsafe."""

    status_code = 409
    code = "duplicate_submission"


class UnsafeRetryError(OperationLedgerError):
    """Retry was requested before the prior outcome was resolved."""

    status_code = 409
    code = "unsafe_retry"


class OperationNotReconcilableError(OperationLedgerError):
    """The operation is not in a state that reconciliation can resolve."""

    status_code = 409
    code = "operation_not_reconcilable"

    def __init__(self, state: ExternalOperationState) -> None:
        super().__init__(f"Operation in state {state.value} does not require reconciliation.")
        self.state = state


class ReconciliationConflictError(OperationLedgerError):
    """The operation changed while the provider was queried."""

    status_code = 409
    code = "reconciliation_conflict"
