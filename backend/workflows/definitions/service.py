"""Workflow definition and version services (CF-040).

Invariants enforced here, not merely documented:

* a logical workflow and its versions are separate records;
* a draft version is the editable buffer (OD-23): its graph and checksum may
  be replaced in place, while a published version never changes again;
* publishing never mutates an existing published version - edits create a new
  draft version or change the current draft, so published history stays
  append-only;
* a published version cannot be published again;
* rollback only repoints ``active_version_id`` at an earlier *published*
  version; it never rewrites a version row;
* every lookup and mutation is tenant-scoped, and every configuration change
  appends an audit row;
* the graph is validated server-side before draft storage and again before
  publication.

No workflow is executed here. Every draft and publication is validated against
the typed node registry (CF-043), which is the only authority for approved node
types, versions and configuration.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from backend.workflows.definitions.errors import (
    ConcurrentWorkflowUpdateError,
    DuplicateWorkflowKeyError,
    InvalidAutomationPauseStateError,
    InvalidRollbackTargetError,
    InvalidWorkflowInputError,
    PublishedVersionImmutableError,
    WorkflowNotFoundError,
    WorkflowVersionNotFoundError,
)
from backend.workflows.definitions.graph import GraphValidation
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAudit,
    WorkflowDefinitionAuditAction,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.repository import WorkflowDefinitionRepository
from backend.workflows.nodes.validator import validate_registered_graph

Clock = Callable[[], datetime]
_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,119}$")
_MAX_NAME_LENGTH = 200
_MAX_LIST_LIMIT = 100


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _graph_copy(graph: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(graph)


class WorkflowDefinitionService:
    """Create, version, publish and roll back logical workflows."""

    def __init__(
        self,
        repository: WorkflowDefinitionRepository,
        *,
        clock: Clock = _utc_now,
    ) -> None:
        self._repository = repository
        self._clock = clock

    # -- reads ---------------------------------------------------------

    async def list_definitions(
        self,
        tenant_id: UUID,
        *,
        status: WorkflowDefinitionStatus | None = None,
        limit: int = 50,
    ) -> list[WorkflowDefinition]:
        """Return the tenant's logical workflows, newest first."""
        if limit < 1 or limit > _MAX_LIST_LIMIT:
            raise InvalidWorkflowInputError(f"limit must be between 1 and {_MAX_LIST_LIMIT}.")
        return list(await self._repository.list_definitions(tenant_id, status=status, limit=limit))

    async def get_definition(self, tenant_id: UUID, workflow_id: UUID) -> WorkflowDefinition:
        """Return one tenant-owned definition or raise not-found."""
        definition = await self._repository.get_definition(tenant_id, workflow_id)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)
        return definition

    async def list_versions(self, tenant_id: UUID, workflow_id: UUID) -> list[WorkflowVersion]:
        """Return every version of a tenant-owned workflow, oldest first."""
        await self.get_definition(tenant_id, workflow_id)
        return list(await self._repository.list_versions(tenant_id, workflow_id))

    async def get_version(
        self, tenant_id: UUID, workflow_id: UUID, version_id: UUID
    ) -> WorkflowVersion:
        """Return one tenant- and workflow-scoped version."""
        version = await self._repository.get_version(tenant_id, workflow_id, version_id)
        if version is None:
            raise WorkflowVersionNotFoundError(version_id)
        return version

    # -- writes --------------------------------------------------------

    async def create_workflow(
        self,
        tenant_id: UUID,
        *,
        actor_membership_id: UUID | None,
        key: str,
        name: str,
        graph: Any,
    ) -> tuple[WorkflowDefinition, WorkflowVersion]:
        """Create a logical workflow and its first draft version."""
        normalized_key = self._normalize_key(key)
        normalized_name = self._normalize_name(name)
        validation = self._validate_graph(graph, require_nodes=False)

        existing = await self._repository.get_definition_by_key(tenant_id, normalized_key)
        if existing is not None:
            raise DuplicateWorkflowKeyError(normalized_key)

        definition = WorkflowDefinition(
            tenant_id=tenant_id,
            key=normalized_key,
            name=normalized_name,
            status=WorkflowDefinitionStatus.DRAFT,
        )
        await self._repository.add_definition(definition)
        version = WorkflowVersion(
            tenant_id=tenant_id,
            workflow_id=definition.id,
            version_number=1,
            graph_json=_graph_copy(graph),
            checksum=validation.checksum,
            status=WorkflowVersionStatus.DRAFT,
        )
        await self._repository.add_version(version)
        await self._repository.add_audit(
            self._audit(
                tenant_id,
                definition.id,
                WorkflowDefinitionAuditAction.CREATED,
                actor_membership_id=actor_membership_id,
                version_id=version.id,
                to_version_id=version.id,
            )
        )
        await self._commit()
        return definition, version

    async def create_draft(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        actor_membership_id: UUID | None,
        graph: Any | None = None,
    ) -> WorkflowVersion:
        """Create the next draft version without touching published history.

        When ``graph`` is omitted the latest version's graph is copied, which
        is the "edit an existing version" path: the edit becomes a new draft
        rather than a mutation of a published row.
        """
        definition = await self._repository.get_definition(tenant_id, workflow_id, for_update=True)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)

        latest = await self._repository.latest_version(tenant_id, workflow_id)
        if graph is None:
            if latest is None:
                raise InvalidWorkflowInputError("A graph is required for the first version.")
            graph = latest.graph_json

        validation = self._validate_graph(graph, require_nodes=False)

        version = WorkflowVersion(
            tenant_id=tenant_id,
            workflow_id=workflow_id,
            version_number=(latest.version_number + 1 if latest else 1),
            graph_json=_graph_copy(graph),
            checksum=validation.checksum,
            status=WorkflowVersionStatus.DRAFT,
        )
        await self._repository.add_version(version)
        await self._repository.add_audit(
            self._audit(
                tenant_id,
                workflow_id,
                WorkflowDefinitionAuditAction.DRAFT_CREATED,
                actor_membership_id=actor_membership_id,
                version_id=version.id,
                from_version_id=definition.active_version_id,
                to_version_id=version.id,
            )
        )
        await self._commit()
        return version

    async def update_draft(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        version_id: UUID,
        *,
        actor_membership_id: UUID | None,
        graph: Any,
    ) -> WorkflowVersion:
        """Replace the graph of an existing draft version in place (CF-091A).

        This is the editor's save path: one row is the editable buffer until it
        is published. Only ``draft`` rows are editable; a published row stays
        immutable here and in the database trigger.

        Concurrency is deliberately last-write-wins, matching the editor's
        single-writer model. The version row is loaded with ``FOR UPDATE``, so
        two writers serialise and the later commit keeps its graph. No ETag or
        optimistic check is added: there is no second writer to detect, and a
        version token would be protocol we cannot yet justify. Publishing still
        revalidates the stored graph with ``require_nodes=True``, so an
        incomplete draft cannot become active.
        """
        definition = await self._repository.get_definition(tenant_id, workflow_id, for_update=True)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)

        version = await self._repository.get_version(
            tenant_id, workflow_id, version_id, for_update=True
        )
        if version is None:
            raise WorkflowVersionNotFoundError(version_id)
        if version.status != WorkflowVersionStatus.DRAFT:
            raise PublishedVersionImmutableError(
                "Only draft versions can be edited; published versions are immutable."
            )

        # Drafts may be partial (same rule as create_draft); publication is the
        # point where the graph must be complete and executable.
        validation = self._validate_graph(graph, require_nodes=False)

        version.graph_json = _graph_copy(graph)
        version.checksum = validation.checksum
        await self._repository.add_audit(
            self._audit(
                tenant_id,
                workflow_id,
                WorkflowDefinitionAuditAction.DRAFT_UPDATED,
                actor_membership_id=actor_membership_id,
                version_id=version.id,
            )
        )
        await self._commit()
        return version

    async def publish(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        version_id: UUID,
        *,
        actor_membership_id: UUID | None,
    ) -> WorkflowVersion:
        """Publish one draft version and activate it.

        Republishing an already-published version is rejected: the row is
        immutable after publication. Graph validation runs again here because
        a stored draft may predate a stricter contract.
        """
        definition = await self._repository.get_definition(tenant_id, workflow_id, for_update=True)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)

        version = await self._repository.get_version(
            tenant_id, workflow_id, version_id, for_update=True
        )
        if version is None:
            raise WorkflowVersionNotFoundError(version_id)
        if version.status == WorkflowVersionStatus.PUBLISHED:
            raise PublishedVersionImmutableError(
                "Published versions are immutable and cannot be republished."
            )

        validation = self._validate_graph(version.graph_json, require_nodes=True)

        previous_active = definition.active_version_id
        version.status = WorkflowVersionStatus.PUBLISHED
        version.published_at = self._clock()
        version.published_by = actor_membership_id
        version.checksum = validation.checksum
        definition.active_version_id = version.id
        if definition.status == WorkflowDefinitionStatus.DRAFT:
            definition.status = WorkflowDefinitionStatus.ACTIVE

        await self._repository.add_audit(
            self._audit(
                tenant_id,
                workflow_id,
                WorkflowDefinitionAuditAction.PUBLISHED,
                actor_membership_id=actor_membership_id,
                version_id=version.id,
                from_version_id=previous_active,
                to_version_id=version.id,
            )
        )
        await self._commit()
        return version

    async def rollback(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        target_version_id: UUID,
        *,
        actor_membership_id: UUID | None,
    ) -> WorkflowDefinition:
        """Point the definition at an earlier published version.

        The target version row is not modified. Rolling back to the version
        already active is an idempotent no-op.
        """
        definition = await self._repository.get_definition(tenant_id, workflow_id, for_update=True)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)

        target = await self._repository.get_version(tenant_id, workflow_id, target_version_id)
        if target is None:
            raise WorkflowVersionNotFoundError(target_version_id)
        if target.status != WorkflowVersionStatus.PUBLISHED:
            raise InvalidRollbackTargetError("Rollback may only target a published version.")
        if definition.active_version_id == target.id:
            return definition

        previous_active = definition.active_version_id
        definition.active_version_id = target.id
        if definition.status == WorkflowDefinitionStatus.DRAFT:
            definition.status = WorkflowDefinitionStatus.ACTIVE

        await self._repository.add_audit(
            self._audit(
                tenant_id,
                workflow_id,
                WorkflowDefinitionAuditAction.ROLLED_BACK,
                actor_membership_id=actor_membership_id,
                version_id=target.id,
                from_version_id=previous_active,
                to_version_id=target.id,
            )
        )
        await self._commit()
        return definition

    # -- automation pause (CF-113) -------------------------------------

    async def pause_automation(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        actor_membership_id: UUID | None,
    ) -> WorkflowDefinition:
        """Stop new triggers/runs while every in-flight run keeps running.

        Only an ``active`` automation can be paused. The definition row is
        locked so two concurrent pause/resume calls serialize.
        """
        definition = await self._repository.get_definition(tenant_id, workflow_id, for_update=True)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)
        if definition.status is not WorkflowDefinitionStatus.ACTIVE:
            raise InvalidAutomationPauseStateError(definition.status.value, "pause")
        definition.status = WorkflowDefinitionStatus.PAUSED
        await self._repository.add_audit(
            self._audit(
                tenant_id,
                workflow_id,
                WorkflowDefinitionAuditAction.PAUSED,
                actor_membership_id=actor_membership_id,
                version_id=definition.active_version_id,
            )
        )
        await self._commit()
        return definition

    async def resume_automation(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        actor_membership_id: UUID | None,
    ) -> WorkflowDefinition:
        """Return a paused automation to ``active`` after revalidation.

        The active version must still be published and its graph must still
        pass publish-grade validation. Integration and policy revalidation are
        not modeled in this card (no definition-to-integration link exists);
        ``docs/engineering/cf-113-automation-pause.md`` states that limitation
        explicitly.
        """
        definition = await self._repository.get_definition(tenant_id, workflow_id, for_update=True)
        if definition is None:
            raise WorkflowNotFoundError(workflow_id)
        if definition.status is not WorkflowDefinitionStatus.PAUSED:
            raise InvalidAutomationPauseStateError(definition.status.value, "resume")
        if definition.active_version_id is None:
            raise InvalidWorkflowInputError("A paused automation has no active version to resume.")
        active = await self._repository.get_version(
            tenant_id, workflow_id, definition.active_version_id
        )
        if active is None or active.status is not WorkflowVersionStatus.PUBLISHED:
            raise InvalidWorkflowInputError("The active version is missing or no longer published.")
        self._validate_graph(active.graph_json, require_nodes=True)
        definition.status = WorkflowDefinitionStatus.ACTIVE
        await self._repository.add_audit(
            self._audit(
                tenant_id,
                workflow_id,
                WorkflowDefinitionAuditAction.RESUMED,
                actor_membership_id=actor_membership_id,
                version_id=active.id,
            )
        )
        await self._commit()
        return definition

    # -- validation ----------------------------------------------------

    def validate(self, graph: Any, *, require_nodes: bool = False) -> GraphValidation:
        """Validate a graph without persisting anything (dry run)."""
        return self._validate_graph(graph, require_nodes=require_nodes)

    def _validate_graph(self, graph: Any, *, require_nodes: bool) -> GraphValidation:
        try:
            return validate_registered_graph(graph, require_nodes=require_nodes)
        except ValueError as error:
            raise InvalidWorkflowInputError(str(error)) from error

    # -- helpers -------------------------------------------------------

    def _normalize_key(self, key: str) -> str:
        if not isinstance(key, str):
            raise InvalidWorkflowInputError("Workflow key must be a string.")
        normalized = key.strip()
        if not _KEY_PATTERN.fullmatch(normalized):
            raise InvalidWorkflowInputError("Workflow key must match ^[a-z][a-z0-9_-]{1,119}$.")
        return normalized

    def _normalize_name(self, name: str) -> str:
        if not isinstance(name, str):
            raise InvalidWorkflowInputError("Workflow name must be a string.")
        normalized = name.strip()
        if not normalized:
            raise InvalidWorkflowInputError("Workflow name must not be empty.")
        if len(normalized) > _MAX_NAME_LENGTH:
            raise InvalidWorkflowInputError(
                f"Workflow name must be at most {_MAX_NAME_LENGTH} characters."
            )
        return normalized

    def _audit(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        action: WorkflowDefinitionAuditAction,
        *,
        actor_membership_id: UUID | None,
        version_id: UUID | None = None,
        from_version_id: UUID | None = None,
        to_version_id: UUID | None = None,
    ) -> WorkflowDefinitionAudit:
        return WorkflowDefinitionAudit(
            tenant_id=tenant_id,
            workflow_id=workflow_id,
            version_id=version_id,
            action=action,
            from_version_id=from_version_id,
            to_version_id=to_version_id,
            actor_membership_id=actor_membership_id,
        )

    async def _commit(self) -> None:
        try:
            await self._repository.commit()
        except IntegrityError as error:
            await self._repository.rollback()
            raise ConcurrentWorkflowUpdateError(
                "A concurrent write conflicted; retry the operation."
            ) from error
