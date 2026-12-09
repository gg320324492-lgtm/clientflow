"""Every V0.2.1 §6 workflow-step transition and attempt lifecycle (CF-041)."""

from __future__ import annotations

import pytest

from backend.workflows.runtime.errors import (
    InvalidAttemptTransitionError,
    InvalidStepTransitionError,
)
from backend.workflows.runtime.models import WorkflowStepAttemptState, WorkflowStepRunState
from backend.workflows.runtime.state_machine import (
    ATTEMPT_TRANSITIONS,
    STEP_TRANSITIONS,
    TERMINAL_ATTEMPT_STATES,
    TERMINAL_STEP_STATES,
    allowed_step_transitions,
    ensure_attempt_transition,
    ensure_step_transition,
)

EXPECTED = {
    WorkflowStepRunState.PENDING: {
        WorkflowStepRunState.RUNNING,
        WorkflowStepRunState.SKIPPED,
        WorkflowStepRunState.CANCELLED,
    },
    WorkflowStepRunState.RUNNING: {
        WorkflowStepRunState.WAITING,
        WorkflowStepRunState.NEEDS_REVIEW,
        WorkflowStepRunState.SUCCEEDED,
        WorkflowStepRunState.RETRYABLE_FAILED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.CANCELLED,
    },
    WorkflowStepRunState.WAITING: {
        WorkflowStepRunState.RUNNING,
        WorkflowStepRunState.CANCELLED,
    },
    WorkflowStepRunState.NEEDS_REVIEW: {
        # CF-134: a retry reopens the step, and a human decision resolves it
        # either way ("continue" -> succeeded, "terminate" -> permanently_failed).
        WorkflowStepRunState.RUNNING,
        WorkflowStepRunState.SUCCEEDED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.CANCELLED,
    },
    WorkflowStepRunState.RETRYABLE_FAILED: {
        WorkflowStepRunState.RUNNING,
        WorkflowStepRunState.CANCELLED,
    },
    WorkflowStepRunState.SUCCEEDED: set(),
    WorkflowStepRunState.SKIPPED: set(),
    WorkflowStepRunState.PERMANENTLY_FAILED: set(),
    WorkflowStepRunState.CANCELLED: set(),
}


def test_step_transition_table_covers_every_state() -> None:
    assert set(STEP_TRANSITIONS) == set(WorkflowStepRunState)
    for state, targets in EXPECTED.items():
        assert set(STEP_TRANSITIONS[state]) == targets, state


def test_terminal_step_states_are_immutable() -> None:
    assert {
        WorkflowStepRunState.SUCCEEDED,
        WorkflowStepRunState.SKIPPED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.CANCELLED,
    } == TERMINAL_STEP_STATES
    for state in TERMINAL_STEP_STATES:
        assert allowed_step_transitions(state) == frozenset()


def test_every_step_state_pair_is_legal_iff_in_the_table() -> None:
    for current in WorkflowStepRunState:
        for target in WorkflowStepRunState:
            if target in EXPECTED[current]:
                ensure_step_transition(current, target)
            else:
                with pytest.raises(InvalidStepTransitionError) as error:
                    ensure_step_transition(current, target)
                assert error.value.current is current
                assert error.value.target is target
                assert error.value.status_code == 409


def test_attempt_advances_once_from_started_to_a_terminal_result() -> None:
    assert ATTEMPT_TRANSITIONS[WorkflowStepAttemptState.STARTED] == frozenset(
        {
            WorkflowStepAttemptState.SUCCEEDED,
            WorkflowStepAttemptState.FAILED,
            WorkflowStepAttemptState.CANCELLED,
        }
    )
    for terminal in TERMINAL_ATTEMPT_STATES:
        assert ATTEMPT_TRANSITIONS[terminal] == frozenset()
        with pytest.raises(InvalidAttemptTransitionError):
            ensure_attempt_transition(terminal, WorkflowStepAttemptState.STARTED)


def test_attempt_cannot_skip_to_started_or_repeat_started() -> None:
    for target in WorkflowStepAttemptState:
        if target is WorkflowStepAttemptState.STARTED:
            with pytest.raises(InvalidAttemptTransitionError):
                ensure_attempt_transition(WorkflowStepAttemptState.STARTED, target)
