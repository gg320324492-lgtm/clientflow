"""The V0.2.1 §7 transition table is enforced, not advisory."""

from __future__ import annotations

import itertools

import pytest

from backend.workflows.operations.errors import InvalidOperationTransitionError
from backend.workflows.operations.models import ExternalOperationState
from backend.workflows.operations.state_machine import (
    CONFIRMED,
    NEEDS_REVIEW,
    OUTCOME_UNKNOWN,
    PERMANENTLY_FAILED,
    PREPARED,
    RECONCILING,
    RETRYABLE_FAILED,
    SUBMITTED,
    allowed_transitions,
    can_transition,
    ensure_transition,
    is_reconcilable,
    is_terminal,
)


def test_every_specified_transition_is_allowed() -> None:
    expected = {
        (PREPARED, SUBMITTED),
        (SUBMITTED, CONFIRMED),
        (SUBMITTED, OUTCOME_UNKNOWN),
        (SUBMITTED, RETRYABLE_FAILED),
        (SUBMITTED, PERMANENTLY_FAILED),
        (OUTCOME_UNKNOWN, RECONCILING),
        (RECONCILING, CONFIRMED),
        (RECONCILING, RETRYABLE_FAILED),
        (RECONCILING, PERMANENTLY_FAILED),
        (RECONCILING, NEEDS_REVIEW),
        (RETRYABLE_FAILED, PREPARED),
    }
    actual = {
        (state, target) for state in ExternalOperationState for target in allowed_transitions(state)
    }
    assert actual == expected


def test_every_other_transition_is_rejected() -> None:
    for current, target in itertools.product(ExternalOperationState, ExternalOperationState):
        if can_transition(current, target):
            continue
        with pytest.raises(InvalidOperationTransitionError):
            ensure_transition(current, target)


@pytest.mark.parametrize("state", [OUTCOME_UNKNOWN, RECONCILING])
def test_outcome_unknown_cannot_go_back_to_submitted(
    state: ExternalOperationState,
) -> None:
    assert not can_transition(state, SUBMITTED)
    # The only legal exit is reconciliation; a blind retry is forbidden.
    with pytest.raises(InvalidOperationTransitionError):
        ensure_transition(state, SUBMITTED)


def test_terminal_states_have_no_exits() -> None:
    for state in (CONFIRMED, PERMANENTLY_FAILED, NEEDS_REVIEW):
        assert is_terminal(state)
        assert allowed_transitions(state) == frozenset()
    assert not is_terminal(RETRYABLE_FAILED)


def test_only_unknown_and_reconciling_are_reconcilable() -> None:
    reconcilable = {state for state in ExternalOperationState if is_reconcilable(state)}
    assert reconcilable == {OUTCOME_UNKNOWN, RECONCILING}
