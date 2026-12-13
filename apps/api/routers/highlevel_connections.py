"""GoHighLevel PIT connection lifecycle API (CF-032).

Routes are tenant-scoped through the server-derived ``TenantContext`` and
require an integration permission. The token is accepted once on create or
rotate and is never returned: every read model carries non-sensitive metadata
only. Connection tests use a synthetic in-process probe; no route can reach the
live HighLevel API.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import problem_response
from apps.api.settings import Settings
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.integrations.highlevel.adapter import (
    WEBHOOK_DEFERRAL_REASON,
    WRITE_DEFERRAL_REASON,
)
from backend.integrations.highlevel.models import (
    HighLevelAuthMode,
    HighLevelConnection,
    HighLevelConnectionStatus,
)
from backend.integrations.highlevel.repository import SqlHighLevelConnectionRepository
from backend.integrations.highlevel.secrets import build_token_box
from backend.integrations.highlevel.service import (
    ConnectionLifecycleError,
    ConnectionSpec,
    HighLevelConnectionService,
)
from backend.shared.security.secret_box import SecretBox

router = APIRouter(tags=["highlevel-connections"])

require_integration_read = require_permission(Permission.INTEGRATION_READ)
require_integration_manage = require_permission(Permission.INTEGRATION_MANAGE)


def build_connection_secret_box(settings: Settings) -> SecretBox:
    """Build the purpose-separated integration-token cipher."""
    configured = settings.highlevel_token_encryption_key
    material = (
        configured.get_secret_value()
        if configured is not None
        else settings.session_secret.get_secret_value()
    )
    return build_token_box(material)


def get_highlevel_connection_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> HighLevelConnectionService:
    """Build the lifecycle service, or use a test-injected override."""
    override = getattr(request.app.state, "highlevel_connection_service", None)
    if override is not None:
        return cast(HighLevelConnectionService, override)

    settings: Settings = request.app.state.settings
    secret_box = getattr(request.app.state, "highlevel_token_box", None)
    if secret_box is None:
        secret_box = build_connection_secret_box(settings)
    return HighLevelConnectionService(
        SqlHighLevelConnectionRepository(db),
        secret_box,
        rotation_days=settings.highlevel_token_rotation_days,
        overlap=timedelta(days=settings.highlevel_token_overlap_days),
    )


async def highlevel_connection_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render connection lifecycle errors as RFC 7807 responses."""
    if not isinstance(exc, ConnectionLifecycleError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class CreateConnectionRequest(BaseModel):
    """Create input. ``token`` is written once and never echoed."""

    location_id: str = Field(min_length=1, max_length=64)
    token: SecretStr = Field(min_length=16, max_length=2048)
    display_name: str = Field(default="", max_length=120)
    scopes: list[str] = Field(default_factory=list, max_length=50)
    auth_mode: HighLevelAuthMode = HighLevelAuthMode.PIT
    token_expires_at: datetime | None = None


class RotateConnectionRequest(BaseModel):
    """Rotation input; the previous token stays valid for the overlap window."""

    token: SecretStr = Field(min_length=16, max_length=2048)
    token_expires_at: datetime | None = None


class ConnectionItem(BaseModel):
    """Connection metadata with no credential or ciphertext field."""

    id: UUID
    location_id: str
    display_name: str
    auth_mode: HighLevelAuthMode
    scopes: list[str]
    status: HighLevelConnectionStatus
    health_status: str
    last_tested_at: datetime | None
    last_test_error_code: str | None
    token_issued_at: datetime
    rotation_due_at: datetime
    rotation_overdue: bool
    token_expires_at: datetime | None
    previous_credential_active: bool
    previous_credential_expires_at: datetime | None
    created_at: datetime
    rotated_at: datetime | None
    revoked_at: datetime | None


class ConnectionListResponse(BaseModel):
    items: list[ConnectionItem]


class ConnectionTestResponse(BaseModel):
    connection: ConnectionItem
    status: str
    checked_at: datetime
    latency_ms: int | None
    synthetic: bool
    error_code: str | None


class RevokeResponse(BaseModel):
    connection: ConnectionItem
    already_revoked: bool


class CapabilitiesResponse(BaseModel):
    """Static, non-sensitive statement of the approved PIT surface."""

    adapter: str = "highlevel-pit"
    auth_mode: str = "pit"
    read_capabilities: list[str]
    write_status: str
    write_reason: str
    webhook_status: str
    webhook_reason: str
    owner_decision: str = "DECISION-20261206-05"
    live_calls_enabled: bool = False
    oauth_app: str = "deferred"


def _to_item(connection: HighLevelConnection, now: datetime) -> ConnectionItem:
    return ConnectionItem(
        id=connection.id,
        location_id=connection.location_id,
        display_name=connection.display_name,
        auth_mode=connection.auth_mode,
        scopes=list(connection.scopes),
        status=connection.status,
        health_status=connection.health_status.value,
        last_tested_at=connection.last_tested_at,
        last_test_error_code=connection.last_test_error_code,
        token_issued_at=connection.token_issued_at,
        rotation_due_at=connection.rotation_due_at,
        rotation_overdue=HighLevelConnectionService.rotation_overdue(connection, now),
        token_expires_at=connection.token_expires_at,
        previous_credential_active=connection.previous_token_ciphertext is not None,
        previous_credential_expires_at=connection.previous_token_overlap_expires_at,
        created_at=connection.created_at,
        rotated_at=connection.rotated_at,
        revoked_at=connection.revoked_at,
    )


def _tenant_ids(authz: AuthorizationService) -> tuple[UUID, UUID]:
    context = authz.context
    return context.tenant_id, context.membership_id


@router.get(
    "/api/v1/integrations/highlevel/capabilities",
    response_model=CapabilitiesResponse,
    summary="Describe the approved, read-first PIT surface",
)
async def get_capabilities(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
) -> CapabilitiesResponse:
    del authz
    return CapabilitiesResponse(
        read_capabilities=["connection_test", "account_context", "contact_search"],
        write_status="deferred",
        write_reason=WRITE_DEFERRAL_REASON,
        webhook_status="unsupported",
        webhook_reason=WEBHOOK_DEFERRAL_REASON,
    )


@router.post(
    "/api/v1/integrations/highlevel/connections",
    dependencies=[Depends(require_csrf)],
    response_model=ConnectionItem,
    status_code=201,
    summary="Store an encrypted PIT connection",
)
async def create_connection(
    payload: CreateConnectionRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
) -> ConnectionItem:
    tenant_id, membership_id = _tenant_ids(authz)
    connection = await service.create(
        tenant_id,
        ConnectionSpec(
            location_id=payload.location_id,
            token=payload.token.get_secret_value(),
            display_name=payload.display_name,
            scopes=tuple(payload.scopes),
            auth_mode=payload.auth_mode,
            token_expires_at=payload.token_expires_at,
        ),
        actor_membership_id=membership_id,
    )
    return _to_item(connection, service_now(service))


def service_now(service: HighLevelConnectionService) -> datetime:
    """Expose the service clock without exporting credentials or state."""
    return service.now()


@router.get(
    "/api/v1/integrations/highlevel/connections",
    response_model=ConnectionListResponse,
    summary="List connections without credential material",
)
async def list_connections(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
) -> ConnectionListResponse:
    tenant_id, _ = _tenant_ids(authz)
    connections = await service.list_connections(tenant_id)
    now = service.now()
    return ConnectionListResponse(items=[_to_item(item, now) for item in connections])


@router.get(
    "/api/v1/integrations/highlevel/connections/{connection_id}",
    response_model=ConnectionItem,
    summary="Read one connection without credential material",
)
async def get_connection(
    connection_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
) -> ConnectionItem:
    tenant_id, _ = _tenant_ids(authz)
    connection = await service.get_connection(tenant_id, connection_id)
    return _to_item(connection, service.now())


@router.post(
    "/api/v1/integrations/highlevel/connections/{connection_id}/rotate",
    dependencies=[Depends(require_csrf)],
    response_model=ConnectionItem,
    summary="Rotate the stored token with a bounded overlap window",
)
async def rotate_connection(
    connection_id: UUID,
    payload: RotateConnectionRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
) -> ConnectionItem:
    tenant_id, membership_id = _tenant_ids(authz)
    connection = await service.rotate(
        tenant_id,
        connection_id,
        payload.token.get_secret_value(),
        actor_membership_id=membership_id,
        token_expires_at=payload.token_expires_at,
    )
    return _to_item(connection, service.now())


@router.post(
    "/api/v1/integrations/highlevel/connections/{connection_id}/revoke",
    dependencies=[Depends(require_csrf)],
    response_model=RevokeResponse,
    summary="Revoke the connection and erase its credentials",
)
async def revoke_connection(
    connection_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
) -> RevokeResponse:
    tenant_id, membership_id = _tenant_ids(authz)
    existing = await service.get_connection(tenant_id, connection_id)
    already_revoked = existing.status is HighLevelConnectionStatus.REVOKED
    connection = await service.revoke(
        tenant_id,
        connection_id,
        actor_membership_id=membership_id,
    )
    return RevokeResponse(
        connection=_to_item(connection, service.now()),
        already_revoked=already_revoked,
    )


@router.post(
    "/api/v1/integrations/highlevel/connections/{connection_id}/test",
    dependencies=[Depends(require_csrf)],
    response_model=ConnectionTestResponse,
    summary="Run the synthetic storage connection test",
)
async def test_connection(
    connection_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
) -> ConnectionTestResponse:
    tenant_id, membership_id = _tenant_ids(authz)
    outcome = await service.test_connection(
        tenant_id,
        connection_id,
        actor_membership_id=membership_id,
    )
    return ConnectionTestResponse(
        connection=_to_item(outcome.connection, service.now()),
        status=str(outcome.status),
        checked_at=outcome.checked_at,
        latency_ms=outcome.latency_ms,
        synthetic=outcome.synthetic,
        error_code=outcome.error_code,
    )


__all__ = [
    "ConnectionLifecycleError",
    "build_connection_secret_box",
    "get_highlevel_connection_service",
    "highlevel_connection_problem_handler",
    "router",
]
