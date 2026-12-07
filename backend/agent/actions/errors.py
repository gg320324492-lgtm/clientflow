"""Expected failures for assistant action proposals (CF-081).

Every error carries a stable ``code`` for the API and a readable message. None
of them leaks a provider body, prompt text or a customer field value.
"""

from __future__ import annotations


class ActionProposalError(Exception):
    """Base class for expected proposal failures."""

    status_code = 400
    code = "action_proposal_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class UnsupportedActionTypeError(ActionProposalError):
    """The requested action is not one of the six frozen types."""

    status_code = 422
    code = "unsupported_action_type"

    def __init__(self, action_type: str) -> None:
        super().__init__(f"Action type {action_type!r} is not an allowed assistant action.")
        self.action_type = action_type


class ActionProposalPermissionDeniedError(ActionProposalError):
    """The caller's role does not grant the action's required permission."""

    status_code = 403
    code = "permission_denied"

    def __init__(self, permission: str, role: str) -> None:
        super().__init__(
            f"The {permission} permission is required to propose this action; "
            f"the {role} role does not grant it."
        )
        self.permission = permission
        self.role = role


class ActionTargetNotFoundError(ActionProposalError):
    """The target does not exist inside the caller's tenant."""

    status_code = 404
    code = "action_target_not_found"

    def __init__(self, target_type: str, target_id: object) -> None:
        super().__init__(f"The {target_type} target {target_id} was not found in this workspace.")
        self.target_type = target_type
        self.target_id = str(target_id)


class ActionTargetNotApplicableError(ActionProposalError):
    """The target exists but its current state cannot accept this action."""

    status_code = 409
    code = "action_target_not_applicable"

    def __init__(self, action_type: str, reason: str) -> None:
        super().__init__(f"Action {action_type!r} cannot be proposed: {reason}")
        self.action_type = action_type
        self.reason = reason


class InvalidActionProposalInputError(ActionProposalError):
    """The request carries a field the action does not accept."""

    status_code = 422
    code = "invalid_action_proposal"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)


class ActionNotConfirmableError(ActionProposalError):
    """The proposal is valid but its effect cannot be applied yet.

    The follow-up actions hit this path: CF-065 models a *terminal per-run
    stop*, not a resumable per-lead pause, so ``lead.followup.pause`` and
    ``lead.followup.resume`` stay non-confirmable instead of pretending to
    flip state nothing reads.
    """

    status_code = 409
    code = "action_not_confirmable"

    def __init__(self, action_type: str, reason: str) -> None:
        super().__init__(f"Action {action_type!r} cannot be confirmed: {reason}")
        self.action_type = action_type
        self.reason = reason


class ActionTargetStateChangedError(ActionProposalError):
    """The target changed after the proposal was issued."""

    status_code = 409
    code = "action_target_state_changed"

    def __init__(self, action_type: str, reason: str) -> None:
        super().__init__(
            f"Action {action_type!r} cannot be confirmed because its target changed: {reason}"
        )
        self.action_type = action_type
        self.reason = reason
