"""Node executor protocol and the registry of implemented nodes (CF-128).

The typed node registry (CF-043) declares *what* a node is; this module
declares *how* a node runs once a ``workflow_step.execute`` job fires.  Five
side-effect-free nodes are implemented:

* ``Validate`` -- checks required fields in the assembled input;
* ``Normalize`` -- canonicalises email/phone values;
* ``StopCondition`` -- emits a terminal output and names the run state;
* ``WaitUntil`` -- computes a durable due time (never sleeps in-process);
* ``HumanReview`` -- parks the step for a human instead of guessing (CF-136).

Every other approved node (``ResolveContact``, ``Qualify``, ``CRMUpsert``,
``SendEmail``) deliberately has **no** executor here.  The worker must fail
such a step permanently with ``node_executor_not_implemented``; it must never
record a success for work that did not happen.

Nothing in this module calls a provider, sends email, invokes AI, reads a
credential or performs an external side effect.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from backend.workflows.nodes.registry import NodeKind
from backend.workflows.nodes.schemas import (
    HumanReviewConfig,
    HumanReviewOutput,
    NormalizeConfig,
    NormalizeOutput,
    StopConditionConfig,
    StopConditionOutput,
    ValidateConfig,
    ValidateOutput,
    WaitUntilConfig,
    WaitUntilOutput,
)
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRun

Clock = Callable[[], datetime]

#: Error code recorded when no executor exists for a node type.
NODE_EXECUTOR_NOT_IMPLEMENTED = "node_executor_not_implemented"
#: Error code recorded when an executor raises.
NODE_EXECUTOR_ERROR = "node_executor_error"
#: Error code recorded when a step's node cannot be found in the run graph.
NODE_NOT_IN_GRAPH = "node_not_in_graph"
#: Error code recorded when the graph configuration fails typed validation.
NODE_CONFIG_INVALID = "node_config_invalid"
#: Error code recorded when ``Validate`` rejects the assembled input.
NODE_VALIDATE_FAILED = "node_validate_failed"


class NodeExecutionOutcome(StrEnum):
    """The outcomes an executor may report.

    ``NEEDS_REVIEW`` (CF-134) parks the step for a human instead of guessing:
    the attempt closes as failed, the step becomes ``needs_review`` and the run
    becomes ``waiting_for_review``. A review decision resolves it.
    """

    SUCCEEDED = "succeeded"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENTLY_FAILED = "permanently_failed"
    NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True, slots=True)
class NodeExecutionContext:
    """Everything one executor may read.

    ``input_summary`` is the flat scalar input assembled from the run's input
    summary and every upstream step's output summary; ``upstream_outputs``
    keeps the per-node split for executors that need to distinguish sources.
    """

    tenant_id: UUID
    step: WorkflowStepRun
    config: BaseModel
    input_summary: Mapping[str, Any]
    upstream_outputs: Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class NodeExecutionResult:
    """A typed executor result.

    ``output`` is the node's typed output model.  ``wait_until`` and
    ``terminal_run_state`` are directives for the worker: the first moves the
    step to ``waiting`` with that due time, the second moves the run to a
    terminal state.  Neither is inferred from the output model itself.
    """

    outcome: NodeExecutionOutcome
    output: BaseModel | None = None
    error_code: str | None = None
    wait_until: datetime | None = None
    terminal_run_state: WorkflowRunState | None = None

    @classmethod
    def succeeded(
        cls,
        output: BaseModel,
        *,
        wait_until: datetime | None = None,
        terminal_run_state: WorkflowRunState | None = None,
    ) -> NodeExecutionResult:
        return cls(
            NodeExecutionOutcome.SUCCEEDED,
            output=output,
            wait_until=wait_until,
            terminal_run_state=terminal_run_state,
        )

    @classmethod
    def retryable(cls, error_code: str, output: BaseModel | None = None) -> NodeExecutionResult:
        return cls(NodeExecutionOutcome.RETRYABLE_FAILED, output=output, error_code=error_code)

    @classmethod
    def permanent(cls, error_code: str, output: BaseModel | None = None) -> NodeExecutionResult:
        return cls(NodeExecutionOutcome.PERMANENTLY_FAILED, output=output, error_code=error_code)

    @classmethod
    def needs_review(
        cls,
        output: BaseModel,
        *,
        error_code: str | None = None,
    ) -> NodeExecutionResult:
        """Park the step for a human; the worker closes it as ``needs_review``.

        Waiting for a person is not an error, so ``error_code`` defaults to
        ``None``. This is not a failure the runtime may retry: no automatic
        attempt follows. A review decision resolves the step into
        ``succeeded`` or ``permanently_failed`` (CF-134, CF-136).
        """
        return cls(NodeExecutionOutcome.NEEDS_REVIEW, output=output, error_code=error_code)


class NodeExecutor(Protocol):
    """One implementation per node type."""

    node_type: str

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        """Run the node.  Must not perform an external side effect."""
        ...


class ExecutorRegistry:
    """Maps a graph ``node_type`` to its executor, if one exists."""

    def __init__(self) -> None:
        self._executors: dict[str, NodeExecutor] = {}

    def register(self, executor: NodeExecutor) -> ExecutorRegistry:
        self._executors[executor.node_type] = executor
        return self

    def resolve(self, node_type: str) -> NodeExecutor | None:
        return self._executors.get(node_type)

    def implemented_types(self) -> frozenset[str]:
        return frozenset(self._executors)


class ValidateExecutor:
    """Check configured required fields before the branch continues."""

    node_type = NodeKind.VALIDATE.value

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, ValidateConfig)
        issues = [
            f"missing:{field}"
            for field in config.required_fields
            if not _has_value(context.input_summary.get(field))
        ]
        output = ValidateOutput(accepted=not issues, issues=issues)
        if output.accepted:
            return NodeExecutionResult.succeeded(output)
        return NodeExecutionResult.permanent(NODE_VALIDATE_FAILED, output=output)


class NormalizeExecutor:
    """Canonicalise email/phone from the assembled input."""

    node_type = NodeKind.NORMALIZE.value

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, NormalizeConfig)
        email = _as_text(context.input_summary.get("email"))
        phone = _as_text(context.input_summary.get("phone"))
        if email is not None and config.trim_whitespace:
            email = email.strip()
        if email is not None and config.email_lowercase:
            email = email.lower()
        if phone is not None and config.trim_whitespace:
            phone = phone.strip()
        if phone is not None and config.phone_format == "e164":
            phone = _normalise_phone(phone)
        return NodeExecutionResult.succeeded(NormalizeOutput(email=email, phone=phone))


class StopConditionExecutor:
    """Emit a terminal output and name the run state it implies."""

    node_type = NodeKind.STOP_CONDITION.value

    _RUN_STATES: Mapping[str, WorkflowRunState] = {
        "completed": WorkflowRunState.SUCCEEDED,
        "suppressed": WorkflowRunState.CANCELLED,
        "disqualified": WorkflowRunState.PERMANENTLY_FAILED,
        "no_match": WorkflowRunState.CANCELLED,
    }

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, StopConditionConfig)
        output = StopConditionOutput(terminal=True, outcome=config.outcome)
        return NodeExecutionResult.succeeded(
            output,
            terminal_run_state=self._RUN_STATES[config.outcome],
        )


class HumanReviewExecutor:
    """Stop the run and wait for a person; never guess a decision.

    The parked step *is* the review task: it holds the ``needs_review`` state
    and every decision lands in ``workflow_step_review``. ``review_task_id``
    therefore carries the step id (see ``HumanReviewOutput``).
    """

    node_type = NodeKind.HUMAN_REVIEW.value

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        # Validate the published config so a malformed graph cannot park a
        # step with a reason nobody wrote. The reason/priority are advisory
        # metadata; the step itself is the durable review task.
        _as_config(context.config, HumanReviewConfig)
        output = HumanReviewOutput(review_task_id=context.step.id, disposition="pending")
        return NodeExecutionResult.needs_review(output)


class WaitUntilExecutor:
    """Compute a durable due time; never sleep in-process."""

    node_type = NodeKind.WAIT_UNTIL.value

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or _utc_now

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, WaitUntilConfig)
        base = _parse_datetime(context.input_summary.get(config.due_field)) or self._clock()
        due_at = base + timedelta(seconds=config.offset_seconds)
        return NodeExecutionResult.succeeded(
            WaitUntilOutput(due_at=due_at),
            wait_until=due_at,
        )


def build_default_registry(*, clock: Clock | None = None) -> ExecutorRegistry:
    """Register every side-effect-free node the runtime implements."""
    return (
        ExecutorRegistry()
        .register(ValidateExecutor())
        .register(NormalizeExecutor())
        .register(StopConditionExecutor())
        .register(WaitUntilExecutor(clock))
        .register(HumanReviewExecutor())
    )


def summarise_output(output: BaseModel) -> dict[str, Any]:
    """Project a typed output into the flat scalar summary the runtime stores.

    The runtime rejects nested payloads, so lists are stored as a joined
    string plus a count, and datetimes/UUIDs are stored as text.
    """
    dumped = output.model_dump(mode="json")
    summary: dict[str, Any] = {}
    for key, value in dumped.items():
        summary[key] = _summarise_value(value)
        if isinstance(value, list):
            summary[f"{key}_count"] = len(value)
    return summary


def _summarise_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:512]
    if isinstance(value, list):
        return ",".join(str(item) for item in value)[:512]
    if isinstance(value, dict):  # pragma: no cover - node outputs are flat today
        return ",".join(f"{key}={item}" for key, item in value.items())[:512]
    return str(value)[:512]


def _as_config(config: BaseModel, expected: type[BaseModel]) -> Any:
    if not isinstance(config, expected):
        # The worker validates against the registry first; this is a guard for
        # a caller that hands an executor the wrong config model.
        raise TypeError(f"expected {expected.__name__}, got {type(config).__name__}")
    return config


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _as_text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _normalise_phone(value: str) -> str:
    """A deterministic E.164-shaped normalisation without external lookups.

    Separators are removed; ``00`` becomes ``+``; a leading ``+`` is kept.
    Numbers without an international prefix stay digit-only, because guessing a
    country code would change the value.
    """
    digits = re.sub(r"\D", "", value)
    if not digits:
        return value
    if value.startswith("00"):
        return "+" + digits[2:]
    if value.startswith("+"):
        return "+" + digits
    return digits


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _utc_now() -> datetime:
    return datetime.now(UTC)
