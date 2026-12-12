"""Workspace settings read/update (CF-163, S10a).

Only ``name`` and ``timezone`` are editable here. ``slug`` is part of the
workspace identity, ``status`` belongs to the lifecycle, and ``locale`` /
business hours need a product decision; all four stay read-only in this card.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from apps.api.problems import ApiProblem
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import Tenant

router = APIRouter(tags=["workspace"])

require_workspace_read = require_permission(Permission.WORKSPACE_READ)
require_workspace_manage = require_permission(Permission.WORKSPACE_MANAGE)

_TIMEZONE_PATTERN = re.compile(r"^(UTC|[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+)*)$")


class WorkspaceSettings(BaseModel):
    """The active workspace's read model."""

    id: UUID
    name: str
    slug: str
    timezone: str
    locale: str
    status: str
    created_at: datetime


class UpdateWorkspaceRequest(BaseModel):
    """Only the two self-service fields; anything else is a 422."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("name", "timezone", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("timezone")
    @classmethod
    def _timezone_shape(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _TIMEZONE_PATTERN.match(value):
            raise ValueError("timezone must be 'UTC' or an IANA Area/City name.")
        return value

    @model_validator(mode="after")
    def _at_least_one(self) -> UpdateWorkspaceRequest:
        if self.name is None and self.timezone is None:
            raise ValueError("At least one of name or timezone is required.")
        return self


def _to_settings(tenant: Tenant) -> WorkspaceSettings:
    return WorkspaceSettings(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        timezone=tenant.timezone,
        locale=tenant.locale,
        status=tenant.status.value,
        created_at=tenant.created_at,
    )


@router.get(
    "/api/v1/settings/workspace",
    response_model=WorkspaceSettings,
    summary="Read the active workspace settings (CF-163)",
)
async def read_workspace_settings(
    authz: Annotated[AuthorizationService, Depends(require_workspace_read)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkspaceSettings:
    """Return the caller's workspace; tenant scope comes from the session."""
    tenant = await db.scalar(select(Tenant).where(Tenant.id == authz.context.tenant_id))
    if tenant is None:
        raise ApiProblem(
            status_code=404,
            code="workspace_not_found",
            detail="The workspace was not found.",
        )
    return _to_settings(tenant)


@router.patch(
    "/api/v1/settings/workspace",
    response_model=WorkspaceSettings,
    summary="Update the active workspace name or timezone (CF-163)",
)
async def update_workspace_settings(
    payload: UpdateWorkspaceRequest,
    authz: Annotated[AuthorizationService, Depends(require_workspace_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkspaceSettings:
    """Update the two self-service fields behind a row lock.

    ``extra="forbid"`` means a caller trying to change ``slug``, ``status`` or
    ``locale`` gets a validation error instead of a silent partial update.
    """
    tenant = await db.scalar(
        select(Tenant).where(Tenant.id == authz.context.tenant_id).with_for_update()
    )
    if tenant is None:
        raise ApiProblem(
            status_code=404,
            code="workspace_not_found",
            detail="The workspace was not found.",
        )
    if payload.name is not None:
        tenant.name = payload.name
    if payload.timezone is not None:
        tenant.timezone = payload.timezone
    await db.commit()
    return _to_settings(tenant)
