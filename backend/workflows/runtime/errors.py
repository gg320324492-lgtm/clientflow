"""Expected workflow-runtime failures, mapped to HTTP status by the API layer."""

from __future__ import annotations

from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepAttemptState,
    WorkflowStepRunState,
)


class WorkflowRuntimeError(Exception):
    """Base class for expected run/step state-machine failures."""

    status_code = 400
    code = "workflow_runtime_error"


class InvalidRuntimeInputError(WorkflowRuntimeError):
    """A caller supplied an empty, malformed or oversized runtime field."""

    status_code = 422
    code = "runtime_input_invalid"


class WorkflowNotActiveError(WorkflowRuntimeError):
    """New trigger rejected: the automation is paused or not active (CF-113)."""

    status_code = 409
    code = "workflow_not_active"

    def __init__(self, workflow_id: object) -> None:
        super().__init__(f"Workflow {workflow_id} is not active; new runs are blocked.")
        self.workflow_id = workflow_id


class WorkflowRunNotFoundError(WorkflowRuntimeError):
    """No run with that id belongs to the caller's tenant."""

    status_code = 404
    code = "workflow_run_not_found"

    def __init__(self, run_id: object) -> None:
        super().__init__(f"Workflow run {run_id} was not found.")
        self.run_id = run_id


class WorkflowStepRunNotFoundError(WorkflowRuntimeError):
    """No step run with that id belongs to the caller's tenant and run."""

    status_code = 404
    code = "workflow_step_run_not_found"

    def __init__(self, step_run_id: object) -> None:
        super().__init__(f"Workflow step run {step_run_id} was not found.")
        self.step_run_id = step_run_id


class InvalidRunTransitionError(WorkflowRuntimeError):
    """The requested run state change is not part of the V0.2.1 §5 machine."""

    status_code = 409
    code = "invalid_run_transition"

    def __init__(self, current: WorkflowRunState, target: WorkflowRunState) -> None:
        super().__init__(f"Run cannot move from {current.value} to {target.value}.")
        self.current = current
        self.target = target


class InvalidStepTransitionError(WorkflowRuntimeError):
    """The requested step state change is not part of the V0.2.1 §6 machine."""

    status_code = 409
    code = "invalid_step_transition"

    def __init__(self, current: WorkflowStepRunState, target: WorkflowStepRunState) -> None:
        super().__init__(f"Step cannot move from {current.value} to {target.value}.")
        self.current = current
        self.target = target


class InvalidAttemptTransitionError(WorkflowRuntimeError):
    """An attempt was advanced after it became terminal or skipped a state."""

    status_code = 409
    code = "invalid_attempt_transition"

    def __init__(
        self,
        current: WorkflowStepAttemptState,
        target: WorkflowStepAttemptState,
    ) -> None:
        super().__init__(f"Attempt cannot move from {current.value} to {target.value}.")
        self.current = current
        self.target = target


class ResolvedContactNotCandidateError(WorkflowRuntimeError):
    """A review chose a contact that is not among the parked step's candidates.

    CF-142: ``continue`` may name the contact an ambiguous ``ResolveContact``
    step should resolve to, but only one the executor actually surfaced. This
    keeps a caller from pointing the run at any contact in the tenant.
    """

    status_code = 422
    code = "resolved_contact_not_candidate"

    def __init__(self, contact_id: object) -> None:
        super().__init__(f"Contact {contact_id} is not a candidate for this review.")
        self.contact_id = contact_id


class WorkflowVersionNotRunnableError(WorkflowRuntimeError):
    """The version is missing for this tenant or has not been published."""

    status_code = 409
    code = "workflow_version_not_runnable"

    def __init__(self, version_id: object) -> None:
        super().__init__(f"Workflow version {version_id} is not published for this tenant.")
        self.version_id = version_id


class WorkflowRunNotActiveError(WorkflowRuntimeError):
    """The run is terminal and cannot accept a new step."""

    status_code = 409
    code = "workflow_run_not_active"

    def __init__(self, run_id: object, state: WorkflowRunState) -> None:
        super().__init__(f"Workflow run {run_id} is {state.value} and cannot change.")
        self.run_id = run_id
        self.state = state


class DuplicateStepNodeError(WorkflowRuntimeError):
    """A step run for that node already exists inside the run."""

    status_code = 409
    code = "duplicate_step_node"

    def __init__(self, node_id: str) -> None:
        super().__init__(f"Step run for node {node_id!r} already exists in this run.")
        self.node_id = node_id


class NoActiveAttemptError(WorkflowRuntimeError):
    """A step has no ``started`` attempt to finish or link to."""

    status_code = 409
    code = "no_active_attempt"


class ActiveAttemptError(WorkflowRuntimeError):
    """A direct terminal step transition was attempted while an attempt ran."""

    status_code = 409
    code = "active_attempt_present"

    def __init__(self, step_run_id: object) -> None:
        super().__init__(
            f"Step run {step_run_id} has a started attempt; finish it through finish_step_attempt."
        )
        self.step_run_id = step_run_id


class RetryNotAllowedError(WorkflowRuntimeError):
    """A manual retry was requested for a step that is not safely retryable.

    The reason is a stable ``RetryReason`` value so the API can explain the
    block without exposing provider internals.
    """

    status_code = 409
    code = "retry_not_allowed"

    def __init__(self, step_run_id: object, reason: str, detail: str = "") -> None:
        message = f"Step run {step_run_id} is not retryable: {reason}."
        if detail:
            message = f"{message} {detail}"
        super().__init__(message)
        self.step_run_id = step_run_id
        self.reason = reason


class CancellationNotAllowedError(WorkflowRuntimeError):
    """The run or one of its steps cannot be cancelled in its current state."""

    status_code = 409
    code = "cancellation_not_allowed"

    def __init__(self, run_id: object, state: WorkflowRunState) -> None:
        super().__init__(f"Workflow run {run_id} in state {state.value} cannot be cancelled.")
        self.run_id = run_id
        self.state = state


class ReconciliationNotAllowedError(WorkflowRuntimeError):
    """No linked operation is in a state that reconciliation can resolve."""

    status_code = 409
    code = "reconciliation_not_allowed"


class ActionProposalNotFoundError(WorkflowRuntimeError):
    """No proposal with that id belongs to the caller's tenant."""

    status_code = 404
    code = "action_proposal_not_found"

    def __init__(self, proposal_id: object) -> None:
        super().__init__(f"Action proposal {proposal_id} was not found.")
        self.proposal_id = proposal_id


class ActionProposalExpiredError(WorkflowRuntimeError):
    """The proposal's confirmation window has closed."""

    status_code = 409
    code = "action_proposal_expired"

    def __init__(self, proposal_id: object) -> None:
        super().__init__(f"Action proposal {proposal_id} has expired.")
        self.proposal_id = proposal_id


class ActionProposalNotUsableError(WorkflowRuntimeError):
    """The proposal was already confirmed or cancelled, or was never proposed."""

    status_code = 409
    code = "action_proposal_not_usable"

    def __init__(self, proposal_id: object, status: str) -> None:
        super().__init__(f"Action proposal {proposal_id} is {status} and cannot be used.")
        self.proposal_id = proposal_id
        self.status = status


class ActionProposalTokenInvalidError(WorkflowRuntimeError):
    """The supplied one-time token does not match the stored hash."""

    status_code = 403
    code = "action_proposal_token_invalid"


class ActionProposalScopeMismatchError(WorkflowRuntimeError):
    """The confirmation does not target the run/step the proposal was issued for."""

    status_code = 409
    code = "action_proposal_scope_mismatch"

    def __init__(self, proposal_id: object) -> None:
        super().__init__(f"Action proposal {proposal_id} does not match the requested action.")
        self.proposal_id = proposal_id
