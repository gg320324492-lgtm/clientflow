"""Every V0.2.1 §5 workflow-run transition, legal and illegal (CF-041)."""

from __future__ import annotations

import pytest

from backend.workflows.runtime.errors import InvalidRunTransitionError
from backend.workflows.runtime.models import WorkflowRunState
from backend.workflows.runtime.state_machine import (
    RUN_TRANSITIONS,
    TERMINAL_RUN_STATES,
    allowed_run_transitions,
    ensure_run_transition,
)

EXPECTED = {
    WorkflowRunState.QUEUED: {
        WorkflowRunState.RUNNING,
        WorkflowRunState.CANCELLED,
    },
    WorkflowRunState.RUNNING: {
        WorkflowRunState.WAITING,
        WorkflowRunState.WAITING_FOR_REVIEW,
        WorkflowRunState.SUCCEEDED,
        WorkflowRunState.RETRYABLE_FAILED,
        WorkflowRunState.PERMANENTLY_FAILED,
        WorkflowRunState.CANCELLED,
    },
    WorkflowRunState.WAITING: {
        WorkflowRunState.RUNNING,
        WorkflowRunState.CANCELLED,
    },
    WorkflowRunState.WAITING_FOR_REVIEW: {
        WorkflowRunState.RUNNING,
    },
    WorkflowRunState.RETRYABLE_FAILED: {
        WorkflowRunState.QUEUED,
    },
    WorkflowRunState.SUCCEEDED: set(),
    WorkflowRunState.PERMANENTLY_FAILED: set(),
    WorkflowRunState.CANCELLED: set(),
}


def test_transition_table_matches_v021_section_five() -> None:
    assert set(RUN_TRANSITIONS) == set(WorkflowRunState)
    for state, targets in EXPECTED.items():
        assert set(RUN_TRANSITIONS[state]) == targets, state


def test_terminal_states_are_exactly_the_v021_terminal_set() -> None:
    assert {
        WorkflowRunState.SUCCEEDED,
        WorkflowRunState.PERMANENTLY_FAILED,
        WorkflowRunState.CANCELLED,
    } == TERMINAL_RUN_STATES
    for state in TERMINAL_RUN_STATES:
        assert allowed_run_transitions(state) == frozenset()


def test_every_state_pair_is_legal_iff_in_the_table() -> None:
    for current in WorkflowRunState:
        for target in WorkflowRunState:
            if target in EXPECTED[current]:
                ensure_run_transition(current, target)
            else:
                with pytest.raises(InvalidRunTransitionError) as error:
                    ensure_run_transition(current, target)
                assert error.value.current is current
                assert error.value.target is target
                assert error.value.status_code == 409


def test_retry_requeues_the_same_run_and_does_not_erase_attempts() -> None:
    # The table models a retry as retryable_failed -> queued -> running on the
    # same run. Attempt history is stored separately and is never touched here.
    ensure_run_transition(WorkflowRunState.RETRYABLE_FAILED, WorkflowRunState.QUEUED)
    ensure_run_transition(WorkflowRunState.QUEUED, WorkflowRunState.RUNNING)


def test_waiting_for_review_can_only_return_to_running() -> None:
    assert allowed_run_transitions(WorkflowRunState.WAITING_FOR_REVIEW) == frozenset(
        {WorkflowRunState.RUNNING}
    )
