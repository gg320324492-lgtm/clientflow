"""Webhook endpoint lifecycle API (CF-105).

All routes are tenant-scoped through the server-derived ``TenantContext`` and
require an explicit integration permission. A new secret appears exactly once,
in the create or rotate response; every other representation omits credential
material entirely.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem, problem_response
from apps.api.settings import Settings
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.domain.models import SourceEventProcessingState
from backend.leads.intake.deliveries import (
    DEFAULT_DELIVERY_LIMIT,
    MAX_DELIVERY_LIMIT,
    MAX_DELIVERY_OFFSET,
    SqlWebhookDeliveryRepository,
    WebhookDeliveryError,
    WebhookDeliveryService,
)
from backend.leads.intake.lifecycle import (
    EndpointLifecycleError,
    EndpointSpec,
    WebhookEndpointLifecycleService,
    endpoint_readiness,
)
from backend.leads.intake.lifecycle_repository import (
    SqlWebhookEndpointLifecycleRepository,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookIdempotencyMode,
)
from backend.shared.security.secret_box import SecretBox

router = APIRouter(tags=["webhook-endpoints"])

require_integration_read = require_permission(Permission.INTEGRATION_READ)
require_integration_manage = require_permission(Permission.INTEGRATION_MANAGE)


def build_secret_box(settings: Settings) -> SecretBox:
    """Build the endpoint-secret cipher from configured application material."""
    configured = settings.webhook_secret_encryption_key
    material = (
        configured.get_secret_value()
        if configured is not None
        else settings.session_secret.get_secret_value()
    )
    return SecretBox.from_application_secret(material)


def get_webhook_lifecycle_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WebhookEndpointLifecycleService:
    """Build the lifecycle service, or use a test-injected override."""
    override = getattr(request.app.state, "webhook_lifecycle_service", None)
    if override is not None:
        return cast(WebhookEndpointLifecycleService, override)

    settings: Settings = request.app.state.settings
    secret_box = getattr(request.app.state, "webhook_secret_box", None)
    if secret_box is None:
        secret_box = build_secret_box(settings)
    return WebhookEndpointLifecycleService(
        SqlWebhookEndpointLifecycleRepository(db),
        secret_box,
        max_rotation_overlap=timedelta(
            seconds=settings.webhook_secret_rotation_max_overlap_seconds
        ),
    )


async def endpoint_lifecycle_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render lifecycle domain errors as RFC 7807 responses."""
    if not isinstance(exc, EndpointLifecycleError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class CreateEndpointRequest(BaseModel):
    """Configuration for a new inbound endpoint."""

    source: str = Field(min_length=1, max_length=50)
    auth_mode: WebhookAuthMode
    idempotency_mode: WebhookIdempotencyMode
    source_event_id_path: str | None = Field(default=None, max_length=200)
    workflow_definition_id: UUID | None = None


class BindWorkflowRequest(BaseModel):
    """Set (or clear, with ``null``) the automation accepted events start."""

    workflow_definition_id: UUID | None = None


class RotateSecretRequest(BaseModel):
    """Optional explicit overlap before the previous secret stops working."""

    overlap_seconds: int = Field(default=0, ge=0)


class EndpointItem(BaseModel):
    """Endpoint metadata without any credential material."""

    id: UUID
    source: str
    endpoint_key: str
    auth_mode: WebhookAuthMode
    idempotency_mode: WebhookIdempotencyMode
    source_event_id_path: str | None = None
    workflow_definition_id: UUID | None = None
    status: str
    created_at: datetime
    rotated_at: datetime | None = None
    revoked_at: datetime | None = None
    last_tested_at: datetime | None = None
    production_ready: bool
    readiness_blockers: list[str]


class EndpointListResponse(BaseModel):
    """The tenant's endpoint inventory."""

    items: list[EndpointItem]


class DeliveryItem(BaseModel):
    """One inbound delivery as the operations console sees it.

    Only operational fields are exposed. ``payload_metadata``,
    ``encrypted_payload_ref`` and ``idempotency_key`` never leave the database:
    raw payload material is not persisted by the retention policy.
    """

    id: UUID
    source: str
    source_event_id: str | None = None
    identity_mode: str | None = None
    processing_state: SourceEventProcessingState
    payload_hash: str
    lead_id: UUID | None = None
    received_at: datetime


class DeliveryListResponse(BaseModel):
    """One page of an endpoint's inbound deliveries plus the filtered total."""

    items: list[DeliveryItem]
    total: int
    limit: int
    offset: int


class CreateEndpointResponse(EndpointItem):
    """A created endpoint plus its one-time plaintext secret."""

    secret: str
    secret_shown_once: bool = True


class RotateSecretResponse(BaseModel):
    """The rotated endpoint plus its one-time plaintext secret."""

    endpoint: EndpointItem
    secret: str
    secret_shown_once: bool = True
    previous_secret_expires_at: datetime | None


class RevokeResponse(BaseModel):
    """Revocation outcome; repeated calls are idempotent."""

    endpoint: EndpointItem
    already_revoked: bool


class EndpointTestResponse(BaseModel):
    """Synthetic self-test evidence, with outbound delivery suppressed."""

    endpoint: EndpointItem
    test_event_id: str
    identity_mode: WebhookIdempotencyMode
    event_identity_present: bool
    replay_check_passed: bool
    outbound_suppressed: bool
    production_ready: bool
    readiness_blockers: list[str]


def _to_item(endpoint: WebhookEndpoint) -> EndpointItem:
    readiness = endpoint_readiness(endpoint)
    return EndpointItem(
        id=endpoint.id,
        source=endpoint.source,
        endpoint_key=endpoint.endpoint_key,
        auth_mode=endpoint.auth_mode,
        idempotency_mode=endpoint.idempotency_mode,
        source_event_id_path=endpoint.source_event_id_path,
        workflow_definition_id=endpoint.workflow_definition_id,
        status=endpoint.status.value,
        created_at=endpoint.created_at,
        rotated_at=endpoint.rotated_at,
        revoked_at=endpoint.revoked_at,
        last_tested_at=endpoint.last_tested_at,
        production_ready=readiness.production_ready,
        readiness_blockers=list(readiness.blockers),
    )


def _tenant_ids(authz: AuthorizationService) -> tuple[UUID, UUID]:
    context = authz.context
    return context.tenant_id, context.membership_id


@router.post(
    "/api/v1/webhook-endpoints",
    dependencies=[Depends(require_csrf)],
    response_model=CreateEndpointResponse,
    status_code=201,
    summary="Create a webhook endpoint and return its one-time secret",
)
async def create_endpoint(
    payload: CreateEndpointRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
) -> CreateEndpointResponse:
    tenant_id, membership_id = _tenant_ids(authz)
    created = await service.create(
        tenant_id=tenant_id,
        membership_id=membership_id,
        spec=EndpointSpec(
            source=payload.source,
            auth_mode=payload.auth_mode,
            idempotency_mode=payload.idempotency_mode,
            source_event_id_path=payload.source_event_id_path,
            workflow_definition_id=payload.workflow_definition_id,
        ),
    )
    item = _to_item(created.endpoint)
    return CreateEndpointResponse(
        **item.model_dump(),
        secret=created.secret,
        secret_shown_once=True,
    )


@router.get(
    "/api/v1/webhook-endpoints",
    response_model=EndpointListResponse,
    summary="List webhook endpoints without secret values",
)
async def list_endpoints(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
) -> EndpointListResponse:
    tenant_id, _ = _tenant_ids(authz)
    endpoints = await service.list(tenant_id=tenant_id)
    return EndpointListResponse(items=[_to_item(endpoint) for endpoint in endpoints])


def get_webhook_delivery_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WebhookDeliveryService:
    """构建投递记录读取服务（只读，不接触任何写入路径）。"""
    return WebhookDeliveryService(SqlWebhookDeliveryRepository(db))


@router.get(
    "/api/v1/webhook-endpoints/{endpoint_id}/deliveries",
    response_model=DeliveryListResponse,
    summary="List an endpoint's inbound delivery records, newest first",
)
async def list_endpoint_deliveries(
    endpoint_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[
        WebhookDeliveryService,
        Depends(get_webhook_delivery_service),
    ],
    limit: Annotated[int, Query(ge=1, le=MAX_DELIVERY_LIMIT)] = DEFAULT_DELIVERY_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_DELIVERY_OFFSET)] = 0,
    processing_state: Annotated[SourceEventProcessingState | None, Query()] = None,
    lead_id: Annotated[UUID | None, Query()] = None,
) -> DeliveryListResponse:
    """读取端点的入站投递记录：到达、去重与最终线索。

    租户由服务端派生；未知端点与跨租户端点返回同一个 404。响应只含运维字段，
    不含任何原始或加密负载引用。
    """
    tenant_id, _ = _tenant_ids(authz)
    try:
        page = await service.list_deliveries(
            tenant_id=tenant_id,
            endpoint_id=endpoint_id,
            processing_state=processing_state,
            lead_id=lead_id,
            limit=limit,
            offset=offset,
        )
    except WebhookDeliveryError as error:
        raise _delivery_problem(error) from None
    return DeliveryListResponse(
        items=[
            DeliveryItem(
                id=item.id,
                source=item.source,
                source_event_id=item.source_event_id,
                identity_mode=item.identity_mode,
                processing_state=item.processing_state,
                payload_hash=item.payload_hash,
                lead_id=item.lead_id,
                received_at=item.received_at,
            )
            for item in page.items
        ],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def _delivery_problem(error: WebhookDeliveryError) -> ApiProblem:
    """把投递读取错误映射为 RFC 7807 响应。"""
    return ApiProblem(
        status_code=error.status_code,
        code=error.code,
        detail=error.detail,
    )


@router.patch(
    "/api/v1/webhook-endpoints/{endpoint_id}/workflow-binding",
    dependencies=[Depends(require_csrf)],
    response_model=EndpointItem,
    summary="Bind or unbind the workflow an endpoint's accepted events start",
)
async def bind_workflow(
    endpoint_id: UUID,
    payload: BindWorkflowRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
) -> EndpointItem:
    tenant_id, membership_id = _tenant_ids(authz)
    endpoint = await service.bind_workflow(
        tenant_id=tenant_id,
        endpoint_id=endpoint_id,
        membership_id=membership_id,
        workflow_definition_id=payload.workflow_definition_id,
    )
    return _to_item(endpoint)


@router.post(
    "/api/v1/webhook-endpoints/{endpoint_id}/rotate-secret",
    dependencies=[Depends(require_csrf)],
    response_model=RotateSecretResponse,
    summary="Rotate an endpoint secret with an explicit overlap window",
)
async def rotate_secret(
    endpoint_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
    payload: RotateSecretRequest | None = None,
) -> RotateSecretResponse:
    tenant_id, membership_id = _tenant_ids(authz)
    rotated = await service.rotate(
        tenant_id=tenant_id,
        endpoint_id=endpoint_id,
        membership_id=membership_id,
        overlap_seconds=payload.overlap_seconds if payload is not None else 0,
    )
    return RotateSecretResponse(
        endpoint=_to_item(rotated.endpoint),
        secret=rotated.secret,
        secret_shown_once=True,
        previous_secret_expires_at=rotated.previous_secret_expires_at,
    )


@router.post(
    "/api/v1/webhook-endpoints/{endpoint_id}/revoke",
    dependencies=[Depends(require_csrf)],
    response_model=RevokeResponse,
    summary="Revoke a webhook endpoint",
)
async def revoke_endpoint(
    endpoint_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
) -> RevokeResponse:
    tenant_id, membership_id = _tenant_ids(authz)
    endpoint, already_revoked = await service.revoke(
        tenant_id=tenant_id,
        endpoint_id=endpoint_id,
        membership_id=membership_id,
    )
    return RevokeResponse(endpoint=_to_item(endpoint), already_revoked=already_revoked)


@router.post(
    "/api/v1/webhook-endpoints/{endpoint_id}/test",
    dependencies=[Depends(require_csrf)],
    response_model=EndpointTestResponse,
    summary="Run a synthetic identity and replay self-test",
)
async def test_endpoint(
    endpoint_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
) -> EndpointTestResponse:
    tenant_id, membership_id = _tenant_ids(authz)
    result = await service.run_test(
        tenant_id=tenant_id,
        endpoint_id=endpoint_id,
        membership_id=membership_id,
    )
    return EndpointTestResponse(
        endpoint=_to_item(result.endpoint),
        test_event_id=result.test_event_id,
        identity_mode=result.identity_mode,
        event_identity_present=result.event_identity_present,
        replay_check_passed=result.replay_check_passed,
        outbound_suppressed=result.outbound_suppressed,
        production_ready=result.production_ready,
        readiness_blockers=list(result.readiness_blockers),
    )
