"""Persistence boundary for workflow definitions and versions (CF-040).

Every lookup is tenant-scoped. A definition or version owned by another
tenant behaves exactly like a missing one, so the API cannot probe tenant
boundaries. Mutations lock the definition row (``SELECT ... FOR UPDATE``) so
two concurrent publishes/drafts cannot compute the same next version number.

The repository only inserts audit rows; it never updates or deletes them.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAudit,
    WorkflowDefinitionStatus,
    WorkflowVersion,
)


class WorkflowDefinitionRepository(Protocol):
    """Persistence operations used by the definition service."""

    async def get_definition(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowDefinition | None:
        """Return one tenant-owned definition, optionally row-locked."""
        ...

    async def get_definition_by_key(self, tenant_id: UUID, key: str) -> WorkflowDefinition | None:
        """Return the tenant's definition for a unique key."""
        ...

    async def list_definitions(
        self,
        tenant_id: UUID,
        *,
        status: WorkflowDefinitionStatus | None = None,
        limit: int = 50,
    ) -> Sequence[WorkflowDefinition]:
        """Return the tenant's definitions, newest first."""
        ...

    async def list_versions(self, tenant_id: UUID, workflow_id: UUID) -> Sequence[WorkflowVersion]:
        """Return every version of the workflow, oldest first."""
        ...

    async def get_version(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        version_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowVersion | None:
        """Return one tenant- and workflow-scoped version."""
        ...

    async def get_version_by_number(
        self, tenant_id: UUID, workflow_id: UUID, version_number: int
    ) -> WorkflowVersion | None:
        """Return a version by its per-workflow number."""
        ...

    async def latest_version(self, tenant_id: UUID, workflow_id: UUID) -> WorkflowVersion | None:
        """Return the highest-numbered version for a workflow."""
        ...

    async def add_definition(self, definition: WorkflowDefinition) -> None:
        """Stage a new definition row."""
        ...

    async def add_version(self, version: WorkflowVersion) -> None:
        """Stage a new version row."""
        ...

    async def add_audit(self, audit: WorkflowDefinitionAudit) -> None:
        """Stage one append-only audit row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...


class SqlWorkflowDefinitionRepository:
    """SQLAlchemy-backed workflow definition repository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_definition(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowDefinition | None:
        statement = select(WorkflowDefinition).where(
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.id == workflow_id,
        )
        if for_update:
            statement = statement.with_for_update()
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def get_definition_by_key(self, tenant_id: UUID, key: str) -> WorkflowDefinition | None:
        statement = select(WorkflowDefinition).where(
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.key == key,
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def list_definitions(
        self,
        tenant_id: UUID,
        *,
        status: WorkflowDefinitionStatus | None = None,
        limit: int = 50,
    ) -> Sequence[WorkflowDefinition]:
        statement = select(WorkflowDefinition).where(WorkflowDefinition.tenant_id == tenant_id)
        if status is not None:
            statement = statement.where(WorkflowDefinition.status == status)
        statement = statement.order_by(WorkflowDefinition.created_at.desc()).limit(limit)
        result = await self._session.execute(statement)
        return result.scalars().all()

    async def list_versions(self, tenant_id: UUID, workflow_id: UUID) -> Sequence[WorkflowVersion]:
        statement = (
            select(WorkflowVersion)
            .where(
                WorkflowVersion.tenant_id == tenant_id,
                WorkflowVersion.workflow_id == workflow_id,
            )
            .order_by(WorkflowVersion.version_number.asc())
        )
        result = await self._session.execute(statement)
        return result.scalars().all()

    async def get_version(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        version_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowVersion | None:
        statement = select(WorkflowVersion).where(
            WorkflowVersion.tenant_id == tenant_id,
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.id == version_id,
        )
        if for_update:
            statement = statement.with_for_update()
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def get_version_by_number(
        self, tenant_id: UUID, workflow_id: UUID, version_number: int
    ) -> WorkflowVersion | None:
        statement = select(WorkflowVersion).where(
            WorkflowVersion.tenant_id == tenant_id,
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number == version_number,
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def latest_version(self, tenant_id: UUID, workflow_id: UUID) -> WorkflowVersion | None:
        statement = (
            select(WorkflowVersion)
            .where(
                WorkflowVersion.tenant_id == tenant_id,
                WorkflowVersion.workflow_id == workflow_id,
            )
            .order_by(WorkflowVersion.version_number.desc())
            .limit(1)
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def add_definition(self, definition: WorkflowDefinition) -> None:
        self._session.add(definition)
        await self._session.flush()

    async def add_version(self, version: WorkflowVersion) -> None:
        self._session.add(version)
        await self._session.flush()

    async def add_audit(self, audit: WorkflowDefinitionAudit) -> None:
        self._session.add(audit)
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
