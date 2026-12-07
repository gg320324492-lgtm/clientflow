"""Read-only workflow-run tool for the assistant (CF-080).

The tool projects :class:`~backend.workflows.observability.service.RunHistoryService`,
which is already tenant-scoped and already redacts stored summaries. A run that
belongs to another tenant behaves exactly like a missing one.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from backend.agent.tools.base import (
    AssistantToolContext,
    SourceReference,
    ToolObservation,
    UnknownNotice,
)
from backend.workflows.observability.redaction import redact_mapping
from backend.workflows.runtime.errors import WorkflowRunNotFoundError

_RUN_NOT_FOUND = UnknownNotice(
    code="run_not_found",
    message="未找到该运行记录，或它不属于当前工作区。",
)


class RunIdArgs(BaseModel):
    """Allowlisted arguments for ``get_run_detail``."""

    model_config = ConfigDict(extra="forbid")

    run_id: UUID


async def get_run_detail(
    context: AssistantToolContext,
    tenant_id: UUID,
    args: RunIdArgs,
) -> ToolObservation:
    """Read one run's steps, external operations and timeline summary."""
    try:
        detail = await context.run_activity.get_run_activity(tenant_id, args.run_id)
    except WorkflowRunNotFoundError:
        return ToolObservation(
            tool="get_run_detail",
            found=False,
            summary=_RUN_NOT_FOUND.message,
            unknowns=(_RUN_NOT_FOUND,),
            data={"run_id": str(args.run_id)},
        )

    occurred_at = detail.started_at or detail.created_at
    sources: list[SourceReference] = [
        SourceReference(kind="run", id=detail.id, occurred_at=occurred_at)
    ]
    sources.extend(
        SourceReference(kind="step", id=step.id, occurred_at=step.created_at)
        for step in detail.steps
    )
    sources.extend(
        SourceReference(
            kind="external_operation",
            id=operation.id,
            occurred_at=operation.created_at,
        )
        for operation in detail.operations
    )

    return ToolObservation(
        tool="get_run_detail",
        found=True,
        summary=(
            f"运行 {detail.id} 状态为 {detail.state}，"
            f"包含 {len(detail.steps)} 个步骤、{len(detail.operations)} 个外部操作。"
        ),
        sources=tuple(sources),
        data={
            "run": {
                "run_id": str(detail.id),
                "workflow_id": str(detail.workflow_id),
                "state": detail.state,
                "trigger": detail.trigger,
                "correlation_id": detail.correlation_id,
                "started_at": detail.started_at,
                "finished_at": detail.finished_at,
                "created_at": detail.created_at,
                "input_summary": redact_mapping(detail.input_summary),
            },
            "steps": [
                {
                    "step_id": str(step.id),
                    "node_id": step.node_id,
                    "node_type": step.node_type,
                    "state": step.state,
                    "attempt_count": step.attempt_count,
                }
                for step in detail.steps
            ],
            "operations": [
                {
                    "operation_id": str(operation.id),
                    "provider": operation.provider,
                    "operation_type": operation.operation_type,
                    "state": operation.state,
                    "attempt_count": operation.attempt_count,
                }
                for operation in detail.operations
            ],
            "timeline_event_count": len(detail.timeline),
        },
    )
