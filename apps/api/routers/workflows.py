"""Workflow definition and version management API (CF-040).

Routes are tenant-scoped through the server-derived ``TenantContext``.

* Reading definitions/versions requires ``workflow:read`` (all roles).
* Creating a logical workflow, a draft version, editing a draft or validating
  a graph requires ``workflow:manage`` (Admin+).
* Publishing a version or rolling back requires ``workflow:publish`` (Owner).

The registry route is static typed metadata. The validate route is a pure dry
run against the registry: it persists nothing and executes no workflow. Nothing
in this router runs a workflow, calls a provider or exposes credentials.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import problem_response
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.definitions.errors import WorkflowDefinitionError
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.nodes.registry import (
    APPROVED_NODE_TYPES,
    NODE_REGISTRY_VERSION,
    TRIGGER_NODE_TYPE,
    iter_node_definitions,
)

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])

require_workflow_read = require_permission(Permission.WORKFLOW_READ)
require_workflow_manage = require_permission(Permission.WORKFLOW_MANAGE)
require_workflow_publish = require_permission(Permission.WORKFLOW_PUBLISH)


def get_workflow_definition_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowDefinitionService:
    """Build the definition service against the request transaction."""
    return WorkflowDefinitionService(SqlWorkflowDefinitionRepository(db))


async def workflow_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render definition/version failures as RFC 7807 responses."""
    if not isinstance(exc, WorkflowDefinitionError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class WorkflowDefinitionSummary(BaseModel):
    """Non-sensitive identity fields of a logical workflow."""

    id: UUID
    key: str
    name: str
    status: WorkflowDefinitionStatus
    active_version_id: UUID | None
    created_at: datetime
    updated_at: datetime


class WorkflowVersionSummary(BaseModel):
    """Version metadata without the graph payload."""

    id: UUID
    workflow_id: UUID
    version_number: int
    status: WorkflowVersionStatus
    checksum: str
    node_count: int
    created_at: datetime
    published_at: datetime | None


class WorkflowVersionDetail(WorkflowVersionSummary):
    """Version detail adds the immutable graph snapshot."""

    graph: dict[str, Any]


class WorkflowDefinitionDetail(WorkflowDefinitionSummary):
    """Definition detail adds its version history and active version."""

    versions: list[WorkflowVersionSummary]
    active_version: WorkflowVersionDetail | None


class CreateWorkflowRequest(BaseModel):
    """Create a logical workflow and its first draft version."""

    key: str = Field(min_length=2, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    graph: dict[str, Any]


class CreateDraftRequest(BaseModel):
    """Create a new draft version.

    Omitting ``graph`` copies the latest version, which is the "edit" path:
    the change becomes a new draft instead of mutating a published row.
    """

    graph: dict[str, Any] | None = None


class UpdateDraftRequest(BaseModel):
    """Replace a draft version's graph in place (CF-091A).

    The graph is required: unlike ``CreateDraftRequest`` this endpoint never
    copies an existing version, it only saves what the editor holds.
    """

    graph: dict[str, Any]


class ValidateGraphRequest(BaseModel):
    """Dry-run graph validation, optionally requiring publishable content."""

    graph: dict[str, Any]
    require_nodes: bool = False


class ValidateGraphResponse(BaseModel):
    """Result of the dry-run validation."""

    valid: bool
    node_count: int
    edge_count: int
    checksum: str


class NodeSchemaSummary(BaseModel):
    """One approved node type exposed by the read-only registry."""

    type: str
    version: int
    role: str
    editable: bool
    durability: str
    side_effect: str
    description: str
    config_schema: dict[str, Any]
    output_schema: dict[str, Any]


class NodeRegistryResponse(BaseModel):
    """Canonical P0/P1 node registry, without any runtime or provider data."""

    registry_version: int
    trigger_type: str
    approved_node_types: list[str]
    nodes: list[NodeSchemaSummary]


class RollbackRequest(BaseModel):
    """Point the definition at an earlier published version."""

    target_version_id: UUID


def _definition_summary(definition: WorkflowDefinition) -> WorkflowDefinitionSummary:
    return WorkflowDefinitionSummary(
        id=definition.id,
        key=definition.key,
        name=definition.name,
        status=definition.status,
        active_version_id=definition.active_version_id,
        created_at=definition.created_at,
        updated_at=definition.updated_at,
    )


def _node_count(version: WorkflowVersion) -> int:
    nodes = version.graph_json.get("nodes") if isinstance(version.graph_json, dict) else None
    return len(nodes) if isinstance(nodes, list) else 0


def _version_summary(version: WorkflowVersion) -> WorkflowVersionSummary:
    return WorkflowVersionSummary(
        id=version.id,
        workflow_id=version.workflow_id,
        version_number=version.version_number,
        status=version.status,
        checksum=version.checksum,
        node_count=_node_count(version),
        created_at=version.created_at,
        published_at=version.published_at,
    )


def _version_detail(version: WorkflowVersion) -> WorkflowVersionDetail:
    return WorkflowVersionDetail(
        **_version_summary(version).model_dump(),
        graph=version.graph_json,
    )


async def _definition_detail(
    service: WorkflowDefinitionService,
    tenant_id: UUID,
    definition: WorkflowDefinition,
) -> WorkflowDefinitionDetail:
    versions = await service.list_versions(tenant_id, definition.id)
    active = next(
        (version for version in versions if version.id == definition.active_version_id),
        None,
    )
    return WorkflowDefinitionDetail(
        **_definition_summary(definition).model_dump(),
        versions=[_version_summary(version) for version in versions],
        active_version=_version_detail(active) if active is not None else None,
    )


@router.get(
    "",
    response_model=list[WorkflowDefinitionSummary],
    summary="List tenant-owned workflow definitions",
)
async def list_workflows(
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
    workflow_status: Annotated[WorkflowDefinitionStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[WorkflowDefinitionSummary]:
    definitions = await service.list_definitions(
        authz.context.tenant_id, status=workflow_status, limit=limit
    )
    return [_definition_summary(definition) for definition in definitions]


@router.post(
    "",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowDefinitionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create a logical workflow with its first draft version",
)
async def create_workflow(
    payload: CreateWorkflowRequest,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowDefinitionDetail:
    definition, _ = await service.create_workflow(
        authz.context.tenant_id,
        actor_membership_id=authz.context.membership_id,
        key=payload.key,
        name=payload.name,
        graph=payload.graph,
    )
    return await _definition_detail(service, authz.context.tenant_id, definition)


@router.get(
    "/node-registry",
    response_model=NodeRegistryResponse,
    summary="Read the canonical typed node registry (read-only)",
)
async def get_node_registry(
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
) -> NodeRegistryResponse:
    """Return the approved node types and their typed schemas.

    The route is static metadata: it persists nothing, executes no node and
    exposes no credential. The ``workflow:read`` permission is still enforced so
    the registry is not anonymously enumerable.
    """
    nodes = [
        NodeSchemaSummary(
            type=definition.type_value,
            version=definition.versions[0],
            role=definition.role.value,
            editable=definition.editable,
            durability=definition.durability.value,
            side_effect=definition.side_effect.value,
            description=definition.description,
            config_schema=definition.config_model.model_json_schema(),
            output_schema=definition.output_model.model_json_schema(),
        )
        for definition in iter_node_definitions()
    ]
    return NodeRegistryResponse(
        registry_version=NODE_REGISTRY_VERSION,
        trigger_type=TRIGGER_NODE_TYPE.value,
        approved_node_types=[kind.value for kind in APPROVED_NODE_TYPES],
        nodes=nodes,
    )


@router.post(
    "/{workflow_id}/pause",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowDefinitionSummary,
    summary="Pause an automation: block new triggers, keep in-flight runs",
)
async def pause_automation(
    workflow_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowDefinitionSummary:
    definition = await service.pause_automation(
        authz.context.tenant_id,
        workflow_id,
        actor_membership_id=authz.context.membership_id,
    )
    return _definition_summary(definition)


@router.post(
    "/{workflow_id}/resume",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowDefinitionSummary,
    summary="Resume a paused automation after graph revalidation",
)
async def resume_automation(
    workflow_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowDefinitionSummary:
    definition = await service.resume_automation(
        authz.context.tenant_id,
        workflow_id,
        actor_membership_id=authz.context.membership_id,
    )
    return _definition_summary(definition)


@router.get(
    "/{workflow_id}",
    response_model=WorkflowDefinitionDetail,
    summary="Read one workflow definition and its versions",
)
async def get_workflow(
    workflow_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowDefinitionDetail:
    definition = await service.get_definition(authz.context.tenant_id, workflow_id)
    return await _definition_detail(service, authz.context.tenant_id, definition)


@router.get(
    "/{workflow_id}/versions",
    response_model=list[WorkflowVersionSummary],
    summary="List versions of a workflow, oldest first",
)
async def list_versions(
    workflow_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> list[WorkflowVersionSummary]:
    versions = await service.list_versions(authz.context.tenant_id, workflow_id)
    return [_version_summary(version) for version in versions]


@router.get(
    "/{workflow_id}/versions/{version_id}",
    response_model=WorkflowVersionDetail,
    summary="Read one immutable version snapshot",
)
async def get_version(
    workflow_id: UUID,
    version_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowVersionDetail:
    version = await service.get_version(authz.context.tenant_id, workflow_id, version_id)
    return _version_detail(version)


@router.post(
    "/{workflow_id}/versions",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowVersionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create the next draft version without mutating published history",
)
async def create_draft(
    workflow_id: UUID,
    payload: CreateDraftRequest,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowVersionDetail:
    version = await service.create_draft(
        authz.context.tenant_id,
        workflow_id,
        actor_membership_id=authz.context.membership_id,
        graph=payload.graph,
    )
    return _version_detail(version)


@router.put(
    "/{workflow_id}/versions/{version_id}",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowVersionDetail,
    summary="Save edits to a draft version in place; published rows stay immutable",
)
async def update_draft(
    workflow_id: UUID,
    version_id: UUID,
    payload: UpdateDraftRequest,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowVersionDetail:
    version = await service.update_draft(
        authz.context.tenant_id,
        workflow_id,
        version_id,
        actor_membership_id=authz.context.membership_id,
        graph=payload.graph,
    )
    return _version_detail(version)


@router.post(
    "/{workflow_id}/versions/validate",
    dependencies=[Depends(require_csrf)],
    response_model=ValidateGraphResponse,
    summary="Validate a graph without persisting or executing anything",
)
async def validate_graph(
    workflow_id: UUID,
    payload: ValidateGraphRequest,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> ValidateGraphResponse:
    # Confirm the workflow exists in the caller's tenant before dry-run output.
    await service.get_definition(authz.context.tenant_id, workflow_id)
    validation = service.validate(payload.graph, require_nodes=payload.require_nodes)
    return ValidateGraphResponse(
        valid=True,
        node_count=validation.node_count,
        edge_count=validation.edge_count,
        checksum=validation.checksum,
    )


@router.post(
    "/{workflow_id}/versions/{version_id}/publish",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowVersionDetail,
    summary="Publish one draft version; published rows are immutable",
)
async def publish_version(
    workflow_id: UUID,
    version_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_publish)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowVersionDetail:
    version = await service.publish(
        authz.context.tenant_id,
        workflow_id,
        version_id,
        actor_membership_id=authz.context.membership_id,
    )
    return _version_detail(version)


@router.post(
    "/{workflow_id}/rollback",
    dependencies=[Depends(require_csrf)],
    response_model=WorkflowDefinitionDetail,
    summary="Point the definition at an earlier published version",
)
async def rollback_workflow(
    workflow_id: UUID,
    payload: RollbackRequest,
    authz: Annotated[AuthorizationService, Depends(require_workflow_publish)],
    service: Annotated[WorkflowDefinitionService, Depends(get_workflow_definition_service)],
) -> WorkflowDefinitionDetail:
    definition = await service.rollback(
        authz.context.tenant_id,
        workflow_id,
        payload.target_version_id,
        actor_membership_id=authz.context.membership_id,
    )
    return await _definition_detail(service, authz.context.tenant_id, definition)
