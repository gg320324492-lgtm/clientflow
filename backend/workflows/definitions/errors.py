"""Expected workflow-definition failures, mapped to HTTP by the API layer."""

from __future__ import annotations


class WorkflowDefinitionError(Exception):
    """Base class for expected workflow definition/version failures."""

    status_code = 400
    code = "workflow_definition_error"


class InvalidWorkflowInputError(WorkflowDefinitionError):
    """A key, name or graph field is malformed."""

    status_code = 422
    code = "workflow_input_invalid"


class WorkflowNotFoundError(WorkflowDefinitionError):
    """No workflow with that id belongs to the caller's tenant."""

    status_code = 404
    code = "workflow_not_found"

    def __init__(self, workflow_id: object) -> None:
        super().__init__(f"Workflow {workflow_id} was not found.")
        self.workflow_id = workflow_id


class WorkflowVersionNotFoundError(WorkflowDefinitionError):
    """No version with that id belongs to the workflow and tenant."""

    status_code = 404
    code = "workflow_version_not_found"

    def __init__(self, version_id: object) -> None:
        super().__init__(f"Workflow version {version_id} was not found.")
        self.version_id = version_id


class DuplicateWorkflowKeyError(WorkflowDefinitionError):
    """The tenant already has a workflow with this key."""

    status_code = 409
    code = "workflow_key_conflict"

    def __init__(self, key: str) -> None:
        super().__init__(f"A workflow with key '{key}' already exists.")
        self.key = key


class PublishedVersionImmutableError(WorkflowDefinitionError):
    """A published version cannot be edited, republished or rolled into."""

    status_code = 409
    code = "published_version_immutable"


class InvalidVersionStateError(WorkflowDefinitionError):
    """The requested transition is not valid for the version's state."""

    status_code = 409
    code = "invalid_version_state"


class InvalidRollbackTargetError(WorkflowDefinitionError):
    """Rollback may only target an existing published version."""

    status_code = 409
    code = "invalid_rollback_target"


class ConcurrentWorkflowUpdateError(WorkflowDefinitionError):
    """A concurrent write won the race for the same workflow or version."""

    status_code = 409
    code = "concurrent_workflow_update"


class InvalidAutomationPauseStateError(WorkflowDefinitionError):
    """Pause/resume does not apply to the definition's current state (CF-113)."""

    status_code = 409
    code = "invalid_automation_pause_state"

    def __init__(self, current: str, action: str) -> None:
        super().__init__(f"Cannot {action} a workflow whose status is {current}.")
        self.current = current
        self.action = action
