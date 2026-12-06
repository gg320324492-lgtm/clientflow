"""Retry policy, error taxonomy and blind-retry guards (CF-044).

V0.2.1 §6 allows a step retry only when the failure is transient, the external
operation state is reconciled, prior successful side effects are not repeated
and the current policy still allows the action. This module is the pure
decision layer: it never touches a database and never calls a provider.

The critical safety rule (ADR-005, V0.2.1 §7) is that an ambiguous failure —
a timeout after submission, a lost response, an unresolved ledger row — is
**not** retryable. ``OperationErrorClass.UNKNOWN`` therefore blocks a retry
until reconciliation moves the operation to a safe state.

Everything here is deterministic when a random source is injected, so tests
can assert exact backoff bounds.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from random import Random

from backend.workflows.operations.models import OperationErrorClass


class RetryReason(StrEnum):
    """Why a step is or is not eligible for a manual retry."""

    ELIGIBLE = "eligible"
    PERMANENT_FAILURE = "permanent_failure"
    OUTCOME_UNKNOWN = "outcome_unknown"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    SIDE_EFFECT_CONFIRMED = "side_effect_confirmed"
    NEEDS_REVIEW = "needs_review"
    MAX_ATTEMPTS_EXHAUSTED = "max_attempts_exhausted"
    BACKOFF_ACTIVE = "backoff_active"
    STEP_STATE_NOT_RETRYABLE = "step_state_not_retryable"
    RUN_TERMINAL = "run_terminal"


#: Reasons that can never become eligible without a human or reconciliation
#: changing the underlying state first.
HARD_BLOCK_REASONS: frozenset[RetryReason] = frozenset(
    {
        RetryReason.PERMANENT_FAILURE,
        RetryReason.OUTCOME_UNKNOWN,
        RetryReason.RECONCILIATION_REQUIRED,
        RetryReason.SIDE_EFFECT_CONFIRMED,
        RetryReason.RUN_TERMINAL,
    }
)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Bounded exponential backoff with equal jitter.

    ``delay_seconds(attempt_number)`` returns a delay in
    ``[(1 - jitter_ratio) * raw, raw]`` where ``raw`` doubles per attempt and
    is capped by ``max_delay_seconds``. The lower bound keeps a minimum wait
    between attempts; the upper bound prevents a provider stampede.
    """

    max_attempts: int = 5
    base_delay_seconds: float = 30.0
    multiplier: float = 2.0
    max_delay_seconds: float = 3600.0
    jitter_ratio: float = 0.5

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must not be negative")
        if self.multiplier < 1:
            raise ValueError("multiplier must be at least 1")
        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must be >= base_delay_seconds")
        if not 0.0 <= self.jitter_ratio <= 1.0:
            raise ValueError("jitter_ratio must be between 0 and 1")

    def raw_delay_seconds(self, attempt_number: int) -> float:
        """Un-jittered exponential delay for the attempt that just failed."""
        exponent = max(attempt_number - 1, 0)
        return min(self.base_delay_seconds * (self.multiplier**exponent), self.max_delay_seconds)

    def delay_seconds(
        self,
        attempt_number: int,
        *,
        rng: Random | None = None,
    ) -> float:
        """Return the jittered delay for the given failed attempt number."""
        raw = self.raw_delay_seconds(attempt_number)
        source = rng or Random()  # noqa: S311 - jitter is not security-sensitive
        lower = raw * (1.0 - self.jitter_ratio)
        return source.uniform(lower, raw)

    def not_before(
        self,
        attempt_number: int,
        *,
        after: datetime,
        rng: Random | None = None,
    ) -> datetime:
        """Earliest allowed time for the next attempt."""
        return after + timedelta(seconds=self.delay_seconds(attempt_number, rng=rng))


@dataclass(frozen=True, slots=True)
class RetryDecision:
    """Outcome of the pure retry-eligibility check."""

    retryable: bool
    reason: RetryReason
    failure_class: OperationErrorClass | None = None
    next_attempt_number: int = 0
    delay_seconds: float = 0.0
    not_before: datetime | None = None
    detail: str = ""


def evaluate_retry(
    *,
    failure_class: OperationErrorClass | None,
    attempt_count: int,
    policy: RetryPolicy,
    now: datetime,
    last_finished_at: datetime | None = None,
    rng: Random | None = None,
) -> RetryDecision:
    """Decide whether a failed step may start one more attempt.

    The order of checks is deliberate: an ambiguous or permanent failure is
    rejected before backoff or attempt limits, so a caller can never turn an
    ``outcome_unknown`` into a retry by waiting or by exhausting a counter.
    """
    next_attempt = attempt_count + 1
    if failure_class is OperationErrorClass.UNKNOWN:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.OUTCOME_UNKNOWN,
            failure_class=failure_class,
            next_attempt_number=next_attempt,
            detail="Outcome is unknown; reconcile the external operation before retrying.",
        )
    if failure_class is OperationErrorClass.PERMANENT:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.PERMANENT_FAILURE,
            failure_class=failure_class,
            next_attempt_number=next_attempt,
            detail="Permanent failures are not retryable.",
        )
    if attempt_count >= policy.max_attempts:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.MAX_ATTEMPTS_EXHAUSTED,
            failure_class=failure_class,
            next_attempt_number=next_attempt,
            detail="The retry budget is exhausted; send the step to review.",
        )

    delay = policy.delay_seconds(attempt_count, rng=rng)
    not_before = (
        policy.not_before(attempt_count, after=last_finished_at, rng=rng)
        if last_finished_at is not None
        else None
    )
    if not_before is not None and now < not_before:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.BACKOFF_ACTIVE,
            failure_class=failure_class,
            next_attempt_number=next_attempt,
            delay_seconds=delay,
            not_before=not_before,
            detail="The exponential backoff window has not elapsed.",
        )
    return RetryDecision(
        retryable=True,
        reason=RetryReason.ELIGIBLE,
        failure_class=failure_class,
        next_attempt_number=next_attempt,
        delay_seconds=delay,
        not_before=not_before,
        detail="Retry is safe under the current policy.",
    )


Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(UTC)
