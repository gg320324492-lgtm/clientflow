"""The V0.2.1 §7 external-operation state machine.

The transition table is the single authority. Services must call
:func:`ensure_transition` before persisting a state change; no route may set a
state directly. ``needs_review`` and the two terminal failure/success states are
immutable in this card (resolving a review task is a later workflow card).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from backend.workflows.operations.errors import InvalidOperationTransitionError
from backend.workflows.operations.models import ExternalOperationState

PREPARED = ExternalOperationState.PREPARED
SUBMITTED = ExternalOperationState.SUBMITTED
CONFIRMED = ExternalOperationState.CONFIRMED
OUTCOME_UNKNOWN = ExternalOperationState.OUTCOME_UNKNOWN
RECONCILING = ExternalOperationState.RECONCILING
RETRYABLE_FAILED = ExternalOperationState.RETRYABLE_FAILED
PERMANENTLY_FAILED = ExternalOperationState.PERMANENTLY_FAILED
NEEDS_REVIEW = ExternalOperationState.NEEDS_REVIEW

#: Every transition defined by V0.2.1 §7. Anything absent is rejected.
TRANSITIONS: Mapping[ExternalOperationState, frozenset[ExternalOperationState]] = MappingProxyType(
    {
        PREPARED: frozenset({SUBMITTED}),
        SUBMITTED: frozenset({CONFIRMED, OUTCOME_UNKNOWN, RETRYABLE_FAILED, PERMANENTLY_FAILED}),
        OUTCOME_UNKNOWN: frozenset({RECONCILING}),
        RECONCILING: frozenset({CONFIRMED, RETRYABLE_FAILED, PERMANENTLY_FAILED, NEEDS_REVIEW}),
        RETRYABLE_FAILED: frozenset({PREPARED}),
        # Terminal / human-owned in this card.
        CONFIRMED: frozenset(),
        PERMANENTLY_FAILED: frozenset(),
        NEEDS_REVIEW: frozenset(),
    }
)

TERMINAL_STATES: frozenset[ExternalOperationState] = frozenset(
    {CONFIRMED, PERMANENTLY_FAILED, NEEDS_REVIEW}
)


def allowed_transitions(
    state: ExternalOperationState,
) -> frozenset[ExternalOperationState]:
    """Return the states reachable from ``state``."""
    return TRANSITIONS[state]


def can_transition(current: ExternalOperationState, target: ExternalOperationState) -> bool:
    """Whether ``current -> target`` is permitted by the specification."""
    return target in TRANSITIONS[current]


def ensure_transition(current: ExternalOperationState, target: ExternalOperationState) -> None:
    """Raise :class:`InvalidOperationTransitionError` for a forbidden change."""
    if not can_transition(current, target):
        raise InvalidOperationTransitionError(current, target)


def is_terminal(state: ExternalOperationState) -> bool:
    """Whether the operation can no longer change state in this card."""
    return state in TERMINAL_STATES


def is_reconcilable(state: ExternalOperationState) -> bool:
    """Whether reconciliation may run (or resume) for this state."""
    return state in {OUTCOME_UNKNOWN, RECONCILING}
