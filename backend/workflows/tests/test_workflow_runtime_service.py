"""Run/step state-machine service invariants (CF-041).

These tests use the in-memory repository. They prove that the service, not a
route or caller, owns the transition table, the immutable version binding and
append-only attempt numbering.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.workflows.definitions.models import WorkflowVersion, WorkflowVersionStatus
from backend.workflows.runtime.errors import (
    ActiveAttemptError,
    DuplicateStepNodeError,
    InvalidRuntimeInputError,
    InvalidRunTransitionError,
    InvalidStepTransitionError,
    NoActiveAttemptError,
    WorkflowRunNotActiveError,
    WorkflowRunNotFoundError,
    WorkflowStepRunNotFoundError,
    WorkflowVersionNotRunnableError,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttemptState,
    WorkflowStepRunState,
)
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.tests.fakes import FakeRuntimeRepository

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TENANT = UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = UUID("22222222-2222-2222-2222-222222222222")


def _version(
    *,
    tenant_id: UUID = TENANT,
    workflow_id: UUID | None = None,
    status: WorkflowVersionStatus = WorkflowVersionStatus.PUBLISHED,
) -> WorkflowVersion:
    return WorkflowVersion(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=workflow_id or uuid4(),
        version_number=1,
        graph_json={"schema_version": 1, "nodes": [], "edges": []},
        checksum="a" * 64,
        status=status,
    )


def _service(
    version: WorkflowVersion | None = None,
) -> tuple[WorkflowRuntimeService, FakeRuntimeRepository]:
    repository = FakeRuntimeRepository([version] if version is not None else [])
    service = WorkflowRuntimeService(
        repository,
        clock=lambda: NOW,
        correlation_id_factory=lambda: "corr-generated",
    )
    return service, repository


async def _run(service: WorkflowRuntimeService, version: WorkflowVersion) -> WorkflowRun:
    return await service.create_run(TENANT, workflow_version_id=version.id)


async def test_create_run_binds_published_version_and_defaults_correlation() -> None:
    version = _version()
    service, _ = _service(version)

    run = await service.create_run(
        TENANT,
        workflow_version_id=version.id,
        request_id="req-abc",
        input_summary={"lead_ref": "lead-1", "attempt": 1},
    )

    assert run.workflow_id == version.workflow_id
    assert run.workflow_version_id == version.id
    assert run.state is WorkflowRunState.QUEUED
    assert run.correlation_id == "corr-generated"
    assert run.request_id == "req-abc"
    assert run.started_at is None
    assert run.finished_at is None


async def test_create_run_rejects_draft_unknown_and_cross_tenant_versions() -> None:
    draft = _version(status=WorkflowVersionStatus.DRAFT)
    service, _ = _service(draft)
    with pytest.raises(WorkflowVersionNotRunnableError):
        await service.create_run(TENANT, workflow_version_id=draft.id)

    other = _version(tenant_id=OTHER_TENANT)
    service, _ = _service(other)
    with pytest.raises(WorkflowVersionNotRunnableError):
        await service.create_run(TENANT, workflow_version_id=other.id)

    service, _ = _service()
    with pytest.raises(WorkflowVersionNotRunnableError):
        await service.create_run(TENANT, workflow_version_id=uuid4())


async def test_create_run_validates_ids_and_summaries() -> None:
    version = _version()
    service, _ = _service(version)

    with pytest.raises(InvalidRuntimeInputError):
        await service.create_run(TENANT, workflow_version_id=version.id, correlation_id="bad id")

    with pytest.raises(InvalidRuntimeInputError):
        await service.create_run(
            TENANT,
            workflow_version_id=version.id,
            input_summary={"nested": {"raw": "payload"}},
        )

    with pytest.raises(InvalidRuntimeInputError):
        await service.create_run(
            TENANT,
            workflow_version_id=version.id,
            input_summary={"blob": "x" * 4096},
        )


async def test_run_transitions_follow_the_table_and_timestamps() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)

    with pytest.raises(InvalidRunTransitionError):
        await service.transition_run(TENANT, run.id, WorkflowRunState.SUCCEEDED)

    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    assert run.started_at == NOW
    assert run.finished_at is None

    await service.transition_run(TENANT, run.id, WorkflowRunState.WAITING)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RETRYABLE_FAILED)
    await service.transition_run(TENANT, run.id, WorkflowRunState.QUEUED)
    assert run.finished_at is None
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    await service.transition_run(TENANT, run.id, WorkflowRunState.SUCCEEDED)
    assert run.finished_at == NOW

    with pytest.raises(InvalidRunTransitionError):
        await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)


async def test_tenant_isolation_hides_runs_and_steps() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)

    with pytest.raises(WorkflowRunNotFoundError):
        await service.get_run(OTHER_TENANT, run.id)
    with pytest.raises(WorkflowRunNotFoundError):
        await service.transition_run(OTHER_TENANT, run.id, WorkflowRunState.RUNNING)

    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")
    with pytest.raises(WorkflowStepRunNotFoundError):
        await service.get_step(OTHER_TENANT, step.id)


async def test_run_and_step_state_are_separate_dimensions() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")

    attempt = await service.begin_step_attempt(TENANT, step.id)
    await service.finish_step_attempt(
        TENANT,
        step.id,
        outcome=WorkflowStepRunState.SUCCEEDED,
        output_summary={"message_ref": "msg-1"},
    )

    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert run.state is WorkflowRunState.RUNNING
    assert attempt.state is WorkflowStepAttemptState.SUCCEEDED


async def test_duplicate_node_and_terminal_run_step_creation_are_rejected() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")

    with pytest.raises(DuplicateStepNodeError):
        await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")

    await service.transition_run(TENANT, run.id, WorkflowRunState.CANCELLED)
    with pytest.raises(WorkflowRunNotActiveError):
        await service.create_step_run(TENANT, run.id, node_id="other", node_type="Noop")


async def test_attempt_history_is_append_only_and_numbered_per_attempt() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")

    first = await service.begin_step_attempt(TENANT, step.id)
    assert first.attempt_number == 1
    assert step.attempt_count == 1
    assert first.state is WorkflowStepAttemptState.STARTED

    await service.finish_step_attempt(
        TENANT,
        step.id,
        outcome=WorkflowStepRunState.RETRYABLE_FAILED,
        error_code="provider_timeout",
    )
    assert first.state.value == "failed"
    assert first.safe_error_code == "provider_timeout"

    second = await service.begin_step_attempt(
        TENANT, step.id, input_summary_ref="artifact://retry-input"
    )
    assert second.attempt_number == 2
    assert step.attempt_count == 2

    await service.finish_step_attempt(
        TENANT,
        step.id,
        outcome=WorkflowStepRunState.SUCCEEDED,
        output_summary_ref="artifact://output",
    )

    attempts = await service.list_attempts(TENANT, step.id)
    assert [item.attempt_number for item in attempts] == [1, 2]
    assert [item.state for item in attempts] == [
        WorkflowStepAttemptState.FAILED,
        WorkflowStepAttemptState.SUCCEEDED,
    ]
    # Attempt one is terminal and unchanged; a retry appended, never replaced.
    assert attempts[0] is first
    assert attempts[1] is second


async def test_finish_requires_an_active_attempt_and_only_once() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")

    with pytest.raises(NoActiveAttemptError):
        await service.finish_step_attempt(TENANT, step.id, outcome=WorkflowStepRunState.SUCCEEDED)

    await service.begin_step_attempt(TENANT, step.id)
    await service.finish_step_attempt(TENANT, step.id, outcome=WorkflowStepRunState.SUCCEEDED)
    with pytest.raises(NoActiveAttemptError):
        await service.finish_step_attempt(TENANT, step.id, outcome=WorkflowStepRunState.SUCCEEDED)


async def test_terminal_step_rejects_a_new_attempt() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")
    await service.transition_step(TENANT, step.id, WorkflowStepRunState.SKIPPED)

    with pytest.raises(InvalidStepTransitionError):
        await service.begin_step_attempt(TENANT, step.id)


async def test_direct_terminal_transition_is_rejected_while_attempt_is_open() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")
    await service.begin_step_attempt(TENANT, step.id)

    with pytest.raises(ActiveAttemptError):
        await service.transition_step(TENANT, step.id, WorkflowStepRunState.SUCCEEDED)


async def test_transition_step_validates_attempt_inputs() -> None:
    version = _version()
    service, _ = _service(version)
    run = await _run(service, version)
    await service.transition_run(TENANT, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(TENANT, run.id, node_id="send", node_type="SendEmail")

    attempt = await service.begin_step_attempt(TENANT, step.id)
    with pytest.raises(InvalidRuntimeInputError):
        await service.finish_step_attempt(
            TENANT,
            step.id,
            outcome=WorkflowStepRunState.CANCELLED,
            error_code="Not A Code",
        )
    assert attempt.state is WorkflowStepAttemptState.STARTED
