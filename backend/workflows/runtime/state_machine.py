"""The V0.2.1 §5/§6 workflow run and step state machines (CF-041).

The transition tables are the single authority. A service, route or future
worker must call :func:`ensure_run_transition` or
:func:`ensure_step_transition` before persisting a state change; no caller may
set a state directly.

Run and step states are separate dimensions. A run may be ``running`` while a
step is ``waiting`` or ``needs_review``; there is no derived "overall" state.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from backend.workflows.runtime.errors import (
    InvalidAttemptTransitionError,
    InvalidRunTransitionError,
    InvalidStepTransitionError,
)
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepAttemptState,
    WorkflowStepRunState,
)

RUN_QUEUED = WorkflowRunState.QUEUED
RUN_RUNNING = WorkflowRunState.RUNNING
RUN_WAITING = WorkflowRunState.WAITING
RUN_WAITING_FOR_REVIEW = WorkflowRunState.WAITING_FOR_REVIEW
RUN_SUCCEEDED = WorkflowRunState.SUCCEEDED
RUN_RETRYABLE_FAILED = WorkflowRunState.RETRYABLE_FAILED
RUN_PERMANENTLY_FAILED = WorkflowRunState.PERMANENTLY_FAILED
RUN_CANCELLED = WorkflowRunState.CANCELLED

STEP_PENDING = WorkflowStepRunState.PENDING
STEP_RUNNING = WorkflowStepRunState.RUNNING
STEP_WAITING = WorkflowStepRunState.WAITING
STEP_NEEDS_REVIEW = WorkflowStepRunState.NEEDS_REVIEW
STEP_SUCCEEDED = WorkflowStepRunState.SUCCEEDED
STEP_SKIPPED = WorkflowStepRunState.SKIPPED
STEP_RETRYABLE_FAILED = WorkflowStepRunState.RETRYABLE_FAILED
STEP_PERMANENTLY_FAILED = WorkflowStepRunState.PERMANENTLY_FAILED
STEP_CANCELLED = WorkflowStepRunState.CANCELLED

#: Every workflow-run transition defined by V0.2.1 §5. Anything absent is
#: rejected. A retry of a ``retryable_failed`` run re-queues it; attempt
#: history is preserved separately and never erased.
RUN_TRANSITIONS: Mapping[WorkflowRunState, frozenset[WorkflowRunState]] = MappingProxyType(
    {
        RUN_QUEUED: frozenset({RUN_RUNNING, RUN_CANCELLED}),
        RUN_RUNNING: frozenset(
            {
                RUN_WAITING,
                RUN_WAITING_FOR_REVIEW,
                RUN_SUCCEEDED,
                RUN_RETRYABLE_FAILED,
                RUN_PERMANENTLY_FAILED,
                RUN_CANCELLED,
            }
        ),
        RUN_WAITING: frozenset({RUN_RUNNING, RUN_CANCELLED}),
        RUN_WAITING_FOR_REVIEW: frozenset({RUN_RUNNING}),
        RUN_RETRYABLE_FAILED: frozenset({RUN_QUEUED}),
        RUN_SUCCEEDED: frozenset(),
        RUN_PERMANENTLY_FAILED: frozenset(),
        RUN_CANCELLED: frozenset(),
    }
)

#: V0.2.1 §5 terminal states. They are immutable.
TERMINAL_RUN_STATES: frozenset[WorkflowRunState] = frozenset(
    {RUN_SUCCEEDED, RUN_PERMANENTLY_FAILED, RUN_CANCELLED}
)

#: Every workflow-step transition this card allows. V0.2.1 §6 lists the states
#: and retry preconditions; it deliberately leaves the per-edge table to the
#: runtime design, so the conservative table below is the authority. A retry
#: goes ``retryable_failed -> running`` and always starts a new attempt row.
STEP_TRANSITIONS: Mapping[WorkflowStepRunState, frozenset[WorkflowStepRunState]] = MappingProxyType(
    {
        STEP_PENDING: frozenset({STEP_RUNNING, STEP_SKIPPED, STEP_CANCELLED}),
        STEP_RUNNING: frozenset(
            {
                STEP_WAITING,
                STEP_NEEDS_REVIEW,
                STEP_SUCCEEDED,
                STEP_RETRYABLE_FAILED,
                STEP_PERMANENTLY_FAILED,
                STEP_CANCELLED,
            }
        ),
        STEP_WAITING: frozenset({STEP_RUNNING, STEP_CANCELLED}),
        # CF-134: a human review decision resolves the parked step directly.
        # "continue" accepts the node's ambiguous outcome, "terminate" rejects
        # it. Both are terminal for the step; the run settles from the result.
        STEP_NEEDS_REVIEW: frozenset(
            {STEP_RUNNING, STEP_SUCCEEDED, STEP_PERMANENTLY_FAILED, STEP_CANCELLED}
        ),
        STEP_RETRYABLE_FAILED: frozenset({STEP_RUNNING, STEP_CANCELLED}),
        STEP_SUCCEEDED: frozenset(),
        STEP_SKIPPED: frozenset(),
        STEP_PERMANENTLY_FAILED: frozenset(),
        STEP_CANCELLED: frozenset(),
    }
)

#: V0.2.1 §6 terminal step states. A terminal step run is immutable.
TERMINAL_STEP_STATES: frozenset[WorkflowStepRunState] = frozenset(
    {STEP_SUCCEEDED, STEP_SKIPPED, STEP_PERMANENTLY_FAILED, STEP_CANCELLED}
)

#: States in which a worker may take the step and execute its node.
#:
#: ``running`` is included for CF-134. The retry service opens the next attempt
#: and moves the step to ``running`` in one transaction, so the job it then
#: enqueues is claimed by a worker that sees an already-``running`` step. The
#: durable job lease is what makes this safe: only one worker holds the job for
#: a step at a time, so "running with an open attempt" means this worker either
#: resumes a retry or resumes after a crashed lease. ``begin_step_attempt`` is
#: idempotent for that state and never opens a second attempt for the same one.
ATTEMPT_STARTABLE_STEP_STATES: frozenset[WorkflowStepRunState] = frozenset(
    {STEP_PENDING, STEP_RETRYABLE_FAILED, STEP_RUNNING}
)

#: An attempt may advance once from ``started`` to a terminal result.
ATTEMPT_TRANSITIONS: Mapping[WorkflowStepAttemptState, frozenset[WorkflowStepAttemptState]] = (
    MappingProxyType(
        {
            WorkflowStepAttemptState.STARTED: frozenset(
                {
                    WorkflowStepAttemptState.SUCCEEDED,
                    WorkflowStepAttemptState.FAILED,
                    WorkflowStepAttemptState.CANCELLED,
                }
            ),
            WorkflowStepAttemptState.SUCCEEDED: frozenset(),
            WorkflowStepAttemptState.FAILED: frozenset(),
            WorkflowStepAttemptState.CANCELLED: frozenset(),
        }
    )
)

TERMINAL_ATTEMPT_STATES: frozenset[WorkflowStepAttemptState] = frozenset(
    {
        WorkflowStepAttemptState.SUCCEEDED,
        WorkflowStepAttemptState.FAILED,
        WorkflowStepAttemptState.CANCELLED,
    }
)


def allowed_run_transitions(state: WorkflowRunState) -> frozenset[WorkflowRunState]:
    """Return the legal next run states; unknown states have none."""
    return RUN_TRANSITIONS.get(state, frozenset())


def allowed_step_transitions(state: WorkflowStepRunState) -> frozenset[WorkflowStepRunState]:
    """Return the legal next step states; unknown states have none."""
    return STEP_TRANSITIONS.get(state, frozenset())


def ensure_run_transition(current: WorkflowRunState, target: WorkflowRunState) -> None:
    """Raise :class:`InvalidRunTransitionError` unless the edge is defined."""
    if target not in allowed_run_transitions(current):
        raise InvalidRunTransitionError(current, target)


def ensure_step_transition(current: WorkflowStepRunState, target: WorkflowStepRunState) -> None:
    """Raise :class:`InvalidStepTransitionError` unless the edge is defined."""
    if target not in allowed_step_transitions(current):
        raise InvalidStepTransitionError(current, target)


def ensure_attempt_transition(
    current: WorkflowStepAttemptState,
    target: WorkflowStepAttemptState,
) -> None:
    """Raise :class:`InvalidAttemptTransitionError` unless the edge is defined."""
    if target not in ATTEMPT_TRANSITIONS.get(current, frozenset()):
        raise InvalidAttemptTransitionError(current, target)
