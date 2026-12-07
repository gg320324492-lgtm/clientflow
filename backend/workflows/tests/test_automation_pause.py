"""CF-113 automation pause: block new triggers, keep in-flight runs running.

These are service-level invariants. They prove that pause/resume is an audited
definition transition, that new-run creation is rejected while paused, and that
an already-created run continues to advance through its state machine after the
pause — the ADR-015 split.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.workflows.definitions.errors import (
    InvalidAutomationPauseStateError,
    InvalidWorkflowInputError,
)
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAuditAction,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.errors import WorkflowNotActiveError
from backend.workflows.runtime.models import WorkflowRunState
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.tests.fakes import FakeRuntimeRepository, FakeWorkflowRepository

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TENANT = UUID("11111111-1111-1111-1111-111111111111")

PUBLISHABLE_GRAPH = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
    ],
    "edges": [{"from": "trigger", "to": "stop"}],
}
INVALID_GRAPH = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {"id": "unknown", "type": "NotARealNode", "version": 1},
    ],
    "edges": [{"from": "trigger", "to": "unknown"}],
}


def _definition_and_version(
    *,
    status: WorkflowDefinitionStatus = WorkflowDefinitionStatus.ACTIVE,
    graph: dict[str, object] = PUBLISHABLE_GRAPH,
) -> tuple[WorkflowDefinition, WorkflowVersion]:
    workflow_id = uuid4()
    definition = WorkflowDefinition(
        id=workflow_id,
        tenant_id=TENANT,
        key="automation-pause-test",
        name="Automation pause test",
        status=status,
    )
    version = WorkflowVersion(
        id=uuid4(),
        tenant_id=TENANT,
        workflow_id=workflow_id,
        version_number=1,
        graph_json=graph,
        checksum="a" * 64,
        status=WorkflowVersionStatus.PUBLISHED,
    )
    definition.active_version_id = version.id
    return definition, version


def _services(
    *,
    status: WorkflowDefinitionStatus = WorkflowDefinitionStatus.ACTIVE,
    graph: dict[str, object] = PUBLISHABLE_GRAPH,
) -> tuple[
    WorkflowDefinitionService, FakeWorkflowRepository, WorkflowRuntimeService, FakeRuntimeRepository
]:
    definition, version = _definition_and_version(status=status, graph=graph)
    definitions = FakeWorkflowRepository()
    definitions.definitions[definition.id] = definition
    definitions.versions[version.id] = version
    definition_service = WorkflowDefinitionService(definitions, clock=lambda: NOW)

    runtime_repo = FakeRuntimeRepository(versions=[version])
    runtime_repo.definitions[definition.id] = definition
    runtime_service = WorkflowRuntimeService(runtime_repo, clock=lambda: NOW)
    return definition_service, definitions, runtime_service, runtime_repo


async def test_pause_is_audited_and_blocks_new_runs() -> None:
    definition_service, definitions, runtime_service, _ = _services()
    workflow_id = next(iter(definitions.definitions))

    paused = await definition_service.pause_automation(
        TENANT, workflow_id, actor_membership_id=uuid4()
    )

    assert paused.status is WorkflowDefinitionStatus.PAUSED
    assert [audit.action for audit in definitions.audits] == [WorkflowDefinitionAuditAction.PAUSED]
    version = next(iter(definitions.versions.values()))
    with pytest.raises(WorkflowNotActiveError):
        await runtime_service.create_run(TENANT, workflow_version_id=version.id)


async def test_pause_is_rejected_unless_active() -> None:
    definition_service, definitions, _, _ = _services(status=WorkflowDefinitionStatus.DRAFT)
    workflow_id = next(iter(definitions.definitions))

    with pytest.raises(InvalidAutomationPauseStateError):
        await definition_service.pause_automation(TENANT, workflow_id, actor_membership_id=uuid4())
    assert definitions.audits == []


async def test_resume_revalidates_the_graph_and_reactivates() -> None:
    definition_service, definitions, runtime_service, _ = _services()
    workflow_id = next(iter(definitions.definitions))
    version = next(iter(definitions.versions.values()))
    await definition_service.pause_automation(TENANT, workflow_id, actor_membership_id=uuid4())

    resumed = await definition_service.resume_automation(
        TENANT, workflow_id, actor_membership_id=uuid4()
    )

    assert resumed.status is WorkflowDefinitionStatus.ACTIVE
    assert [audit.action for audit in definitions.audits] == [
        WorkflowDefinitionAuditAction.PAUSED,
        WorkflowDefinitionAuditAction.RESUMED,
    ]
    run = await runtime_service.create_run(TENANT, workflow_version_id=version.id)
    assert run.state is WorkflowRunState.QUEUED


async def test_resume_rejects_a_graph_that_no_longer_validates() -> None:
    definition_service, definitions, _, _ = _services()
    workflow_id = next(iter(definitions.definitions))
    version = next(iter(definitions.versions.values()))
    await definition_service.pause_automation(TENANT, workflow_id, actor_membership_id=uuid4())
    version.graph_json = INVALID_GRAPH

    with pytest.raises(InvalidWorkflowInputError):
        await definition_service.resume_automation(TENANT, workflow_id, actor_membership_id=uuid4())
    assert definitions.definitions[workflow_id].status is WorkflowDefinitionStatus.PAUSED


async def test_in_flight_run_continues_after_pause() -> None:
    """ADR-015: pause blocks *new* triggers, never an existing run."""
    definition_service, definitions, runtime_service, _ = _services()
    workflow_id = next(iter(definitions.definitions))
    version = next(iter(definitions.versions.values()))

    run = await runtime_service.create_run(TENANT, workflow_version_id=version.id)
    await definition_service.pause_automation(TENANT, workflow_id, actor_membership_id=uuid4())

    running = await runtime_service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    assert running.state is WorkflowRunState.RUNNING

    finished = await runtime_service.transition_run(TENANT, run.id, WorkflowRunState.SUCCEEDED)
    assert finished.state is WorkflowRunState.SUCCEEDED
    assert finished.finished_at is not None

    # The definition stayed paused throughout; only new runs are refused.
    assert definitions.definitions[workflow_id].status is WorkflowDefinitionStatus.PAUSED
