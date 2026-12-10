"""Read-only run history projections for CF-045.

The service is exercised against the in-memory repositories. Every case uses
synthetic ids and timestamps; no database, provider or credential is
involved.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from backend.workflows.observability.service import RunHistoryService
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
    OperationErrorClass,
)
from backend.workflows.runtime.errors import (
    InvalidRuntimeInputError,
    WorkflowRunNotFoundError,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepReview,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.tests.fakes import (
    FakeOperationRepository,
    FakeRuntimeRepository,
)

TENANT_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER_TENANT_ID = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _at(seconds: int) -> datetime:
    return BASE_TIME + timedelta(seconds=seconds)


def _run(
    *,
    tenant_id: UUID = TENANT_ID,
    created_at: datetime = BASE_TIME,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    state: WorkflowRunState = WorkflowRunState.QUEUED,
    source_event_id: UUID | None = None,
    lead_id: UUID | None = None,
    input_summary: dict[str, object] | None = None,
) -> WorkflowRun:
    return WorkflowRun(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=uuid4(),
        workflow_version_id=uuid4(),
        lead_id=lead_id,
        source_event_id=source_event_id,
        state=state,
        correlation_id="corr-1",
        request_id="req-1",
        input_summary=input_summary,
        started_at=started_at,
        finished_at=finished_at,
        created_at=created_at,
        updated_at=finished_at or started_at or created_at,
    )


def _step(
    run: WorkflowRun,
    *,
    created_at: datetime,
    state: WorkflowStepRunState = WorkflowStepRunState.PENDING,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    error_code: str | None = None,
    input_summary: dict[str, object] | None = None,
    output_summary: dict[str, object] | None = None,
) -> WorkflowStepRun:
    return WorkflowStepRun(
        id=uuid4(),
        tenant_id=run.tenant_id,
        run_id=run.id,
        node_id="send_email",
        node_type="SendEmail",
        state=state,
        attempt_count=1,
        input_summary=input_summary,
        output_summary=output_summary,
        error_code=error_code,
        started_at=started_at,
        finished_at=finished_at,
        created_at=created_at,
        updated_at=finished_at or started_at or created_at,
    )


def _attempt(
    step: WorkflowStepRun,
    *,
    number: int,
    started_at: datetime,
    finished_at: datetime | None = None,
    state: WorkflowStepAttemptState = WorkflowStepAttemptState.STARTED,
    error_code: str | None = None,
) -> WorkflowStepAttempt:
    return WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=step.tenant_id,
        workflow_step_run_id=step.id,
        attempt_number=number,
        state=state,
        started_at=started_at,
        finished_at=finished_at,
        external_operation_id=None,
        provider_request_id=None,
        safe_error_code=error_code,
        input_summary_ref=None,
        output_summary_ref=None,
        created_at=started_at,
    )


def _operation(
    run: WorkflowRun,
    *,
    step: WorkflowStepRun | None = None,
    state: ExternalOperationState = ExternalOperationState.PREPARED,
    created_at: datetime = BASE_TIME,
    last_error_code: str | None = None,
) -> ExternalOperation:
    return ExternalOperation(
        id=uuid4(),
        tenant_id=run.tenant_id,
        run_id=run.id,
        step_run_id=step.id if step is not None else None,
        integration_id=None,
        provider="highlevel",
        operation_type="create_contact",
        idempotency_key=f"idem-{uuid4()}",
        request_fingerprint="f" * 64,
        external_id=None,
        state=state,
        attempt_count=1,
        last_error_code=last_error_code,
        last_error_class=None,
        created_at=created_at,
        updated_at=created_at,
        submitted_at=None,
        last_attempt_at=None,
        completed_at=None,
    )


def _review(
    run: WorkflowRun,
    step: WorkflowStepRun,
    *,
    decision: str = "continue",
    reason: str = "Confirmed from the original enquiry",
    created_at: datetime,
    tenant_id: UUID | None = None,
    actor_membership_id: UUID | None = None,
) -> WorkflowStepReview:
    return WorkflowStepReview(
        id=uuid4(),
        tenant_id=tenant_id or run.tenant_id,
        run_id=run.id,
        step_id=step.id,
        actor_membership_id=actor_membership_id or uuid4(),
        decision=decision,
        reason=reason,
        created_at=created_at,
    )


def _operation_attempt(
    operation: ExternalOperation,
    *,
    sequence: int,
    state: ExternalOperationState,
    recorded_at: datetime,
    error_code: str | None = None,
) -> ExternalOperationAttempt:
    return ExternalOperationAttempt(
        id=uuid4(),
        tenant_id=operation.tenant_id,
        operation_id=operation.id,
        sequence=sequence,
        state=state,
        provider_request_id=None,
        error_code=error_code,
        error_class=None,
        actor="workflow_runtime",
        recorded_at=recorded_at,
    )


def _service() -> tuple[RunHistoryService, FakeRuntimeRepository, FakeOperationRepository]:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    return RunHistoryService(runtime, operations), runtime, operations


async def test_activity_feed_is_tenant_scoped_and_filterable() -> None:
    service, runtime, _ = _service()
    lead_id = uuid4()
    event_source = uuid4()
    oldest = _run(created_at=_at(0), lead_id=lead_id)
    middle = _run(created_at=_at(10), source_event_id=event_source)
    newest = _run(created_at=_at(20), started_at=_at(21), state=WorkflowRunState.RUNNING)
    foreign = _run(tenant_id=OTHER_TENANT_ID, created_at=_at(30))
    for run in (oldest, middle, newest, foreign):
        runtime.runs[run.id] = run

    failed_step = _step(
        middle,
        created_at=_at(11),
        state=WorkflowStepRunState.PERMANENTLY_FAILED,
        error_code="rejected",
    )
    runtime.steps[failed_step.id] = failed_step

    page = await service.list_activity(TENANT_ID, limit=50)
    assert [item.id for item in page.items] == [newest.id, middle.id, oldest.id]

    by_lead = await service.list_activity(TENANT_ID, lead_id=lead_id)
    assert [item.id for item in by_lead.items] == [oldest.id]

    by_source = await service.list_activity(TENANT_ID, source="event")
    assert [item.id for item in by_source.items] == [middle.id]

    by_error = await service.list_activity(TENANT_ID, error_code="rejected")
    assert [item.id for item in by_error.items] == [middle.id]

    by_started = await service.list_activity(TENANT_ID, started_after=_at(15))
    assert [item.id for item in by_started.items] == [newest.id]


async def test_activity_feed_cursor_pages_without_duplicates() -> None:
    service, runtime, _ = _service()
    runs = [_run(created_at=_at(index)) for index in range(5)]
    for run in runs:
        runtime.runs[run.id] = run

    first = await service.list_activity(TENANT_ID, limit=2)
    assert [item.id for item in first.items] == [runs[4].id, runs[3].id]
    assert first.next_cursor is not None

    second = await service.list_activity(
        TENANT_ID,
        limit=2,
        cursor=first.next_cursor,
    )
    assert [item.id for item in second.items] == [runs[2].id, runs[1].id]
    assert second.next_cursor is not None

    third = await service.list_activity(
        TENANT_ID,
        limit=2,
        cursor=second.next_cursor,
    )
    assert [item.id for item in third.items] == [runs[0].id]
    assert third.next_cursor is None


async def test_cross_tenant_run_is_indistinguishable_from_missing() -> None:
    service, runtime, _ = _service()
    foreign = _run(tenant_id=OTHER_TENANT_ID)
    runtime.runs[foreign.id] = foreign

    with pytest.raises(WorkflowRunNotFoundError):
        await service.get_run_activity(TENANT_ID, foreign.id)
    with pytest.raises(WorkflowRunNotFoundError):
        await service.get_timeline(TENANT_ID, foreign.id)


async def test_run_activity_projects_steps_attempts_and_operations() -> None:
    service, runtime, operations = _service()
    run = _run(
        created_at=_at(0),
        started_at=_at(1),
        finished_at=_at(30),
        state=WorkflowRunState.SUCCEEDED,
    )
    runtime.runs[run.id] = run
    step = _step(
        run,
        created_at=_at(2),
        started_at=_at(3),
        finished_at=_at(25),
        state=WorkflowStepRunState.SUCCEEDED,
    )
    runtime.steps[step.id] = step
    first = _attempt(
        step,
        number=1,
        started_at=_at(4),
        finished_at=_at(5),
        state=WorkflowStepAttemptState.FAILED,
        error_code="provider_timeout",
    )
    second = _attempt(
        step,
        number=2,
        started_at=_at(6),
        finished_at=_at(20),
        state=WorkflowStepAttemptState.SUCCEEDED,
    )
    runtime.attempts[first.id] = first
    runtime.attempts[second.id] = second

    operation = _operation(
        run,
        step=step,
        state=ExternalOperationState.OUTCOME_UNKNOWN,
        created_at=_at(7),
    )
    operations.operations.append(operation)
    for sequence, state, offset in (
        (1, ExternalOperationState.PREPARED, 7),
        (2, ExternalOperationState.SUBMITTED, 8),
        (3, ExternalOperationState.OUTCOME_UNKNOWN, 9),
    ):
        operations.attempts.append(
            _operation_attempt(
                operation,
                sequence=sequence,
                state=state,
                recorded_at=_at(offset),
            )
        )

    detail = await service.get_run_activity(TENANT_ID, run.id)

    assert detail.state == "succeeded"
    assert detail.trigger == "manual"
    assert len(detail.steps) == 1
    assert [attempt.attempt_number for attempt in detail.steps[0].attempts] == [1, 2]
    assert detail.steps[0].attempts[0].safe_error is not None
    assert detail.steps[0].attempts[0].safe_error.code == "provider_timeout"
    assert len(detail.operations) == 1
    assert detail.operations[0].state == "outcome_unknown"
    assert detail.operations[0].attempt_count == 1

    event_types = [event.event_type for event in detail.timeline]
    assert event_types[0] == "run.created"
    assert "attempt.started" in event_types
    assert "attempt.finished" in event_types
    assert event_types.count("operation.state_changed") == 3
    assert event_types[-1] == "run.finished"

    timestamps = [event.occurred_at for event in detail.timeline]
    assert timestamps == sorted(timestamps)
    for event in detail.timeline:
        assert event.event_id is not None
        assert event.actor.label


async def test_run_activity_redacts_stored_summaries() -> None:
    service, runtime, _ = _service()
    run = _run(
        input_summary={
            "lead_ref": "lead-1",
            "access_token": "abc123",
            "contact_email": "person@example.com",
        }
    )
    runtime.runs[run.id] = run
    step = _step(
        run,
        created_at=_at(1),
        input_summary={"Authorization": "Bearer abcdefgh12345678"},
        output_summary={"lead_ref": "lead-1", "phone": "+1 555 123 4567"},
    )
    runtime.steps[step.id] = step

    detail = await service.get_run_activity(TENANT_ID, run.id)

    assert detail.input_summary is not None
    assert detail.input_summary["lead_ref"] == "lead-1"
    assert detail.input_summary["access_token"] == "[redacted]"
    assert detail.input_summary["contact_email"] == "[redacted]"
    assert detail.steps[0].input_summary == {"Authorization": "[redacted]"}
    assert detail.steps[0].output_summary == {
        "lead_ref": "lead-1",
        "phone": "[redacted]",
    }


async def test_invalid_limit_and_cursor_are_rejected() -> None:
    service, _, _ = _service()

    with pytest.raises(InvalidRuntimeInputError):
        await service.list_activity(TENANT_ID, limit=0)
    with pytest.raises(InvalidRuntimeInputError):
        await service.list_activity(TENANT_ID, limit=201)
    with pytest.raises(InvalidRuntimeInputError):
        await service.list_activity(TENANT_ID, cursor="not-a-real-cursor")


async def test_timeline_is_ordered_and_has_safe_operation_error() -> None:
    service, runtime, operations = _service()
    run = _run(created_at=_at(0), started_at=_at(1))
    runtime.runs[run.id] = run
    operation = _operation(
        run,
        state=ExternalOperationState.PERMANENTLY_FAILED,
        created_at=_at(2),
        last_error_code="rejected",
    )
    operations.operations.append(operation)
    operations.attempts.append(
        _operation_attempt(
            operation,
            sequence=1,
            state=ExternalOperationState.PERMANENTLY_FAILED,
            recorded_at=_at(3),
            error_code="rejected",
        )
    )

    timeline = await service.get_timeline(TENANT_ID, run.id)

    assert [event.event_type for event in timeline.events] == [
        "run.created",
        "run.started",
        "operation.state_changed",
    ]
    ledger_event = timeline.events[-1]
    assert ledger_event.safe_error is not None
    assert ledger_event.safe_error.category == "permanent"


def test_error_class_values_are_stable() -> None:
    assert OperationErrorClass.UNKNOWN.value == "unknown"


def _review_run(
    service: RunHistoryService,
    runtime: FakeRuntimeRepository,
    *,
    step_state: WorkflowStepRunState = WorkflowStepRunState.SUCCEEDED,
    review_tenant_id: UUID | None = None,
    decision: str = "continue",
    reason: str = "Confirmed from the original enquiry",
) -> tuple[WorkflowRun, WorkflowStepRun, WorkflowStepReview]:
    actor_membership_id = uuid4()
    runtime.review_actor_labels[actor_membership_id] = "Ada Reviewer"
    run = _run(
        created_at=_at(0),
        started_at=_at(1),
        finished_at=_at(30),
        state=WorkflowRunState.SUCCEEDED,
    )
    runtime.runs[run.id] = run
    step = _step(
        run,
        created_at=_at(2),
        started_at=_at(3),
        finished_at=_at(20),
        state=step_state,
    )
    runtime.steps[step.id] = step
    review = _review(
        run,
        step,
        decision=decision,
        reason=reason,
        created_at=_at(20),
        tenant_id=review_tenant_id,
        actor_membership_id=actor_membership_id,
    )
    runtime.reviews.append(review)
    return run, step, review


async def test_timeline_projects_a_continue_review_decision() -> None:
    service, runtime, _ = _service()
    run, step, review = _review_run(service, runtime)

    timeline = await service.get_timeline(TENANT_ID, run.id)

    review_events = [event for event in timeline.events if event.event_type == "review.decided"]
    assert len(review_events) == 1
    event = review_events[0]
    assert event.event_id == review.id
    assert event.run_id == run.id
    assert event.step_run_id == step.id
    assert event.state == "continue"
    assert event.occurred_at == review.created_at
    assert event.actor.type == "user"
    assert event.actor.label == "Ada Reviewer"
    assert event.actor.id == str(review.actor_membership_id)
    assert review.reason in event.summary
    # The decision closes the step's trace: it sorts after ``step.finished``
    # even though both rows share one timestamp in the write transaction.
    types = [item.event_type for item in timeline.events]
    assert types.index("review.decided") > types.index("step.finished")


async def test_timeline_projects_a_terminate_review_decision() -> None:
    service, runtime, _ = _service()
    run, _, review = _review_run(
        service,
        runtime,
        step_state=WorkflowStepRunState.PERMANENTLY_FAILED,
        decision="terminate",
        reason="Duplicate enquiry; stop this branch",
    )

    timeline = await service.get_timeline(TENANT_ID, run.id)

    event = next(item for item in timeline.events if item.event_type == "review.decided")
    assert event.state == "terminate"
    assert "Duplicate enquiry" in event.summary


async def test_timeline_ignores_reviews_owned_by_another_tenant() -> None:
    service, runtime, _ = _service()
    run, _, _ = _review_run(service, runtime, review_tenant_id=OTHER_TENANT_ID)

    timeline = await service.get_timeline(TENANT_ID, run.id)

    assert "review.decided" not in [event.event_type for event in timeline.events]
    foreign = await runtime.list_step_reviews(OTHER_TENANT_ID, run.id)
    assert len(foreign) == 1, "the fake keeps the row; only the tenant projection hides it"


async def test_timeline_without_reviews_keeps_the_pre_cf140_events() -> None:
    service, runtime, _ = _service()
    run = _run(
        created_at=_at(0), started_at=_at(1), finished_at=_at(30), state=WorkflowRunState.SUCCEEDED
    )
    runtime.runs[run.id] = run
    step = _step(
        run,
        created_at=_at(2),
        started_at=_at(3),
        finished_at=_at(20),
        state=WorkflowStepRunState.SUCCEEDED,
    )
    runtime.steps[step.id] = step

    timeline = await service.get_timeline(TENANT_ID, run.id)

    assert [event.event_type for event in timeline.events] == [
        "run.created",
        "run.started",
        "step.created",
        "step.started",
        "step.finished",
        "run.finished",
    ]
