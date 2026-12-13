"""Provider-neutral email connection and sender identity API (CF-118).

Routes are tenant-scoped through the server-derived ``TenantContext`` and
require an integration permission. A credential is accepted once on create or
rotate and is never returned: every read model carries a digest-prefix
fingerprint plus non-sensitive metadata only. Connection tests and sender
verification use injected ports whose defaults refuse all outbound work.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import problem_response
from apps.api.settings import Settings
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.integrations.email.connection import (
    EmailConnection,
    EmailConnectionLifecycleError,
    EmailConnectionService,
    EmailConnectionSpec,
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    SenderIdentitySpec,
    SenderVerificationStatus,
    build_credential_box,
    fingerprint_from_digest,
)
from backend.integrations.email.connection.repository import SqlEmailConnectionRepository
from backend.shared.security.secret_box import SecretBox

router = APIRouter(tags=["email-connections"])

require_integration_read = require_permission(Permission.INTEGRATION_READ)
require_integration_manage = require_permission(Permission.INTEGRATION_MANAGE)


def build_email_credential_secret_box(settings: Settings) -> SecretBox:
    """Build the purpose-separated email credential cipher."""
    configured = settings.highlevel_token_encryption_key
    material = (
        configured.get_secret_value()
        if configured is not None
        else settings.session_secret.get_secret_value()
    )
    return build_credential_box(material)


def get_email_connection_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> EmailConnectionService:
    """Build the lifecycle service, or use a test-injected override."""
    override = getattr(request.app.state, "email_connection_service", None)
    if override is not None:
        return cast(EmailConnectionService, override)

    settings: Settings = request.app.state.settings
    secret_box = getattr(request.app.state, "email_credential_box", None)
    if secret_box is None:
        secret_box = build_email_credential_secret_box(settings)
    transport = getattr(request.app.state, "email_connection_transport", None)
    verifier = getattr(request.app.state, "email_sender_verifier", None)
    return EmailConnectionService(
        SqlEmailConnectionRepository(db),
        secret_box,
        transport=transport,
        verifier=verifier,
    )


async def email_connection_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render connection lifecycle errors as RFC 7807 responses."""
    if not isinstance(exc, EmailConnectionLifecycleError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class CreateEmailConnectionRequest(BaseModel):
    """Create input; the provider credential is accepted once."""

    model_config = ConfigDict(extra="forbid")

    provider: EmailProvider
    region: EmailRegion = EmailRegion.EU
    credential: SecretStr = Field(min_length=16, max_length=2048)


class RotateEmailCredentialRequest(BaseModel):
    """Rotation input; the previous credential stops matching immediately."""

    model_config = ConfigDict(extra="forbid")

    credential: SecretStr = Field(min_length=16, max_length=2048)


class RegisterEmailSenderRequest(BaseModel):
    """Sender identity registration input."""

    model_config = ConfigDict(extra="forbid")

    from_address: str = Field(min_length=3, max_length=320)
    domain: str = Field(min_length=1, max_length=255)
    from_name: str | None = Field(default=None, max_length=120)
    reply_to: str | None = Field(default=None, max_length=320)


class EmailConnectionItem(BaseModel):
    """Connection metadata with no credential or ciphertext field."""

    id: UUID
    provider: EmailProvider
    region: EmailRegion
    status: EmailConnectionStatus
    credential_fingerprint: str
    last_tested_at: datetime | None
    last_test_error_code: str | None
    created_at: datetime
    updated_at: datetime


class EmailConnectionListResponse(BaseModel):
    items: list[EmailConnectionItem]


class EmailConnectionTestResponse(BaseModel):
    """Result of one connection probe with a neutral error code."""

    connection: EmailConnectionItem
    reachable: bool
    checked_at: datetime
    latency_ms: int | None
    synthetic: bool
    error_code: str | None


class EmailSenderItem(BaseModel):
    """Sender identity metadata and its current send readiness."""

    id: UUID
    connection_id: UUID
    from_address: str
    from_name: str | None
    reply_to: str | None
    domain: str
    verification_status: SenderVerificationStatus
    verified_at: datetime | None
    last_verification_error_code: str | None
    send_ready: bool
    created_at: datetime
    updated_at: datetime


class EmailSenderVerifyResponse(BaseModel):
    sender: EmailSenderItem
    approved: bool


def _tenant_id(authz: AuthorizationService) -> UUID:
    return authz.context.tenant_id


def _to_connection_item(connection: EmailConnection) -> EmailConnectionItem:
    return EmailConnectionItem(
        id=connection.id,
        provider=connection.provider,
        region=connection.region,
        status=connection.status,
        credential_fingerprint=fingerprint_from_digest(connection.credential_digest),
        last_tested_at=connection.last_tested_at,
        last_test_error_code=connection.last_test_error_code,
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


def _to_sender_item(sender: EmailSenderIdentity, ready: bool) -> EmailSenderItem:
    return EmailSenderItem(
        id=sender.id,
        connection_id=sender.connection_id,
        from_address=sender.from_address,
        from_name=sender.from_name,
        reply_to=sender.reply_to,
        domain=sender.domain,
        verification_status=sender.verification_status,
        verified_at=sender.verified_at,
        last_verification_error_code=sender.last_verification_error_code,
        send_ready=ready,
        created_at=sender.created_at,
        updated_at=sender.updated_at,
    )


@router.post(
    "/api/v1/integrations/email/connections",
    dependencies=[Depends(require_csrf)],
    response_model=EmailConnectionItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create a provider connection with a one-time credential",
)
async def create_email_connection(
    payload: CreateEmailConnectionRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> EmailConnectionItem:
    raw_credential = payload.credential.get_secret_value()
    connection = await service.create_connection(
        _tenant_id(authz),
        EmailConnectionSpec(
            provider=payload.provider,
            credential=raw_credential,
            region=payload.region,
        ),
    )
    return _to_connection_item(connection)


@router.get(
    "/api/v1/integrations/email/connections",
    response_model=EmailConnectionListResponse,
    summary="List provider connections without credential material",
)
async def list_email_connections(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> EmailConnectionListResponse:
    connections = await service.list_connections(_tenant_id(authz))
    return EmailConnectionListResponse(
        items=[_to_connection_item(connection) for connection in connections]
    )


@router.post(
    "/api/v1/integrations/email/connections/{connection_id}/rotate",
    dependencies=[Depends(require_csrf)],
    response_model=EmailConnectionItem,
    summary="Rotate the stored credential and reset verification",
)
async def rotate_email_credential(
    connection_id: UUID,
    payload: RotateEmailCredentialRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> EmailConnectionItem:
    connection = await service.rotate_credential(
        _tenant_id(authz),
        connection_id,
        payload.credential.get_secret_value(),
    )
    return _to_connection_item(connection)


@router.post(
    "/api/v1/integrations/email/connections/{connection_id}/test",
    dependencies=[Depends(require_csrf)],
    response_model=EmailConnectionTestResponse,
    summary="Probe the connection through an injected transport",
)
async def test_email_connection(
    connection_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> EmailConnectionTestResponse:
    report = await service.test_connection(_tenant_id(authz), connection_id)
    return EmailConnectionTestResponse(
        connection=_to_connection_item(report.connection),
        reachable=report.reachable,
        checked_at=report.checked_at,
        latency_ms=report.latency_ms,
        synthetic=report.synthetic,
        error_code=report.error_code,
    )


@router.post(
    "/api/v1/integrations/email/connections/{connection_id}/senders",
    dependencies=[Depends(require_csrf)],
    response_model=EmailSenderItem,
    status_code=status.HTTP_201_CREATED,
    summary="Register an unverified sender identity",
)
async def register_email_sender(
    connection_id: UUID,
    payload: RegisterEmailSenderRequest,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> EmailSenderItem:
    tenant_id = _tenant_id(authz)
    sender = await service.register_sender(
        tenant_id,
        connection_id,
        SenderIdentitySpec(
            from_address=payload.from_address,
            domain=payload.domain,
            from_name=payload.from_name,
            reply_to=payload.reply_to,
        ),
    )
    readiness = await service.send_readiness(tenant_id, sender.id)
    return _to_sender_item(sender, readiness.ready)


@router.post(
    "/api/v1/integrations/email/senders/{sender_id}/verify",
    dependencies=[Depends(require_csrf)],
    response_model=EmailSenderVerifyResponse,
    summary="Ask the injected verifier to verify a sender identity",
)
async def verify_email_sender(
    sender_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_manage)],
    service: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> EmailSenderVerifyResponse:
    tenant_id = _tenant_id(authz)
    report = await service.verify_sender(tenant_id, sender_id)
    readiness = await service.send_readiness(tenant_id, sender_id)
    return EmailSenderVerifyResponse(
        sender=_to_sender_item(report.sender, readiness.ready),
        approved=report.approved,
    )


__all__ = [
    "EmailConnectionLifecycleError",
    "build_email_credential_secret_box",
    "email_connection_problem_handler",
    "get_email_connection_service",
    "router",
]
