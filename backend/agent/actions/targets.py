"""Tenant-scoped target resolution for action proposals (CF-081).

The service must prove that a proposal's target exists **inside the caller's
tenant** before it writes anything. Each lookup below binds ``tenant_id`` in
the SQL predicate, so a cross-tenant id behaves exactly like a missing one.
The database repeats the guarantee through the proposal's composite typed
foreign keys.

Labels are deliberately non-PII: a lead's ``source`` and a short id, a
workflow definition's name, and a step run's node type/id. Customer names,
message text and addresses never appear in a proposal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import Membership
from backend.leads.domain.models import Lead
from backend.workflows.definitions.models import WorkflowDefinition, WorkflowDefinitionStatus
from backend.workflows.runtime.models import WorkflowStepRun


@dataclass(frozen=True, slots=True)
class ResolvedLeadTarget:
    """A tenant-owned lead and a safe display label."""

    id: UUID
    label: str
    assigned_membership_id: UUID | None


@dataclass(frozen=True, slots=True)
class ResolvedAutomationTarget:
    """A tenant-owned workflow definition and its current status."""

    id: UUID
    label: str
    status: WorkflowDefinitionStatus


@dataclass(frozen=True, slots=True)
class ResolvedStepRunTarget:
    """A tenant-owned workflow step run and its parent run."""

    id: UUID
    label: str
    run_id: UUID


class ActionTargetRepository(Protocol):
    """Read-only target lookups used by the proposal service."""

    async def get_lead(self, tenant_id: UUID, lead_id: UUID) -> ResolvedLeadTarget | None: ...

    async def get_workflow_definition(
        self, tenant_id: UUID, workflow_id: UUID
    ) -> ResolvedAutomationTarget | None: ...

    async def get_step_run(
        self, tenant_id: UUID, step_run_id: UUID
    ) -> ResolvedStepRunTarget | None: ...

    async def get_membership(self, tenant_id: UUID, membership_id: UUID) -> bool: ...


def _short(identifier: UUID) -> str:
    return str(identifier)[:8]


class SqlActionTargetRepository:
    """SQLAlchemy implementation bound to one request session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_lead(self, tenant_id: UUID, lead_id: UUID) -> ResolvedLeadTarget | None:
        row = (
            await self._session.execute(
                select(Lead.id, Lead.source, Lead.assigned_membership_id).where(
                    Lead.tenant_id == tenant_id,
                    Lead.id == lead_id,
                    Lead.deleted_at.is_(None),
                )
            )
        ).first()
        if row is None:
            return None
        return ResolvedLeadTarget(
            id=row.id,
            label=f"lead {row.source} {_short(row.id)}",
            assigned_membership_id=row.assigned_membership_id,
        )

    async def get_workflow_definition(
        self, tenant_id: UUID, workflow_id: UUID
    ) -> ResolvedAutomationTarget | None:
        row = (
            await self._session.execute(
                select(
                    WorkflowDefinition.id, WorkflowDefinition.name, WorkflowDefinition.status
                ).where(
                    WorkflowDefinition.tenant_id == tenant_id,
                    WorkflowDefinition.id == workflow_id,
                )
            )
        ).first()
        if row is None:
            return None
        return ResolvedAutomationTarget(id=row.id, label=row.name, status=row.status)

    async def get_step_run(
        self, tenant_id: UUID, step_run_id: UUID
    ) -> ResolvedStepRunTarget | None:
        row = (
            await self._session.execute(
                select(
                    WorkflowStepRun.id,
                    WorkflowStepRun.run_id,
                    WorkflowStepRun.node_type,
                    WorkflowStepRun.node_id,
                ).where(
                    WorkflowStepRun.tenant_id == tenant_id,
                    WorkflowStepRun.id == step_run_id,
                )
            )
        ).first()
        if row is None:
            return None
        return ResolvedStepRunTarget(
            id=row.id,
            label=f"{row.node_type} step {row.node_id}",
            run_id=row.run_id,
        )

    async def get_membership(self, tenant_id: UUID, membership_id: UUID) -> bool:
        found = await self._session.scalar(
            select(Membership.id).where(
                Membership.tenant_id == tenant_id,
                Membership.id == membership_id,
            )
        )
        return found is not None
