"""Workspace settings read/update (CF-163, CF-168, S10a).

``name``, ``timezone`` and ``business_hours`` are editable here. ``slug`` is
part of the workspace identity and ``status``/``locale`` belong to the
lifecycle/product surface; those three stay read-only in this card.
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

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import Tenant

router = APIRouter(tags=["workspace"])

require_workspace_read = require_permission(Permission.WORKSPACE_READ)
require_workspace_manage = require_permission(Permission.WORKSPACE_MANAGE)

_TIMEZONE_PATTERN = re.compile(r"^(UTC|[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+)*)$")

_BUSINESS_HOUR_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_BUSINESS_HOURS_DAY_KEYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


class WorkspaceSettings(BaseModel):
    """The active workspace's read model."""

    id: UUID
    name: str
    slug: str
    timezone: str
    locale: str
    status: str
    created_at: datetime
    business_hours: dict[str, object] | None = None


class UpdateWorkspaceRequest(BaseModel):
    """Only the self-service fields; anything else is a 422."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    business_hours: dict[str, object] | None = None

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

    @field_validator("business_hours")
    @classmethod
    def _validate_business_hours(
        cls,
        value: dict[str, object] | None,
    ) -> dict[str, object] | None:
        if value is None:
            return None
        return _validate_business_hours_payload(value)

    @model_validator(mode="after")
    def _at_least_one(self) -> UpdateWorkspaceRequest:
        provided = self.model_fields_set
        if not provided & {"name", "timezone", "business_hours"}:
            raise ValueError("At least one of name, timezone or business_hours is required.")
        return self


def _validate_business_hours_payload(
    value: dict[str, object],
) -> dict[str, object]:
    """Seven day keys exactly; each null (closed) or open<close HH:MM pair."""
    if set(value.keys()) != set(_BUSINESS_HOURS_DAY_KEYS):
        raise ValueError(
            "business_hours must have exactly the seven keys: "
            "monday, tuesday, wednesday, thursday, friday, saturday, sunday."
        )
    validated: dict[str, object] = {}
    for day in _BUSINESS_HOURS_DAY_KEYS:
        entry = value[day]
        if entry is None:
            validated[day] = None
            continue
        if not isinstance(entry, dict) or set(entry.keys()) != {"open", "close"}:
            raise ValueError(f"{day} must be null or an object with open and close.")
        opening = entry["open"]
        closing = entry["close"]
        if not isinstance(opening, str) or not isinstance(closing, str):
            raise ValueError(f"{day} open/close must be HH:MM strings.")
        if not _BUSINESS_HOUR_PATTERN.match(opening) or not _BUSINESS_HOUR_PATTERN.match(closing):
            raise ValueError(f"{day} open/close must be 24-hour HH:MM values.")
        if opening >= closing:
            raise ValueError(f"{day} open must be earlier than close.")
        validated[day] = {"open": opening, "close": closing}
    return validated


def _to_settings(tenant: Tenant) -> WorkspaceSettings:
    return WorkspaceSettings(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        timezone=tenant.timezone,
        locale=tenant.locale,
        status=tenant.status.value,
        created_at=tenant.created_at,
        business_hours=tenant.business_hours,
    )


@router.get(
    "/api/v1/settings/workspace",
    response_model=WorkspaceSettings,
    summary="Read the active workspace settings (CF-163, CF-168)",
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
    dependencies=[Depends(require_csrf)],
    response_model=WorkspaceSettings,
    summary="Update the active workspace settings (CF-163, CF-168)",
)
async def update_workspace_settings(
    payload: UpdateWorkspaceRequest,
    authz: Annotated[AuthorizationService, Depends(require_workspace_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkspaceSettings:
    """Update the self-service fields behind a row lock.

    ``extra="forbid"`` means a caller trying to change ``slug``, ``status`` or
    ``locale`` gets a validation error instead of a silent partial update.
    A ``null`` ``business_hours`` clears the setting (CF-168).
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
    if "business_hours" in payload.model_fields_set:
        # 显式 null 表示清除；其他情况只在提供了值时写入。
        tenant.business_hours = payload.business_hours
    await db.commit()
    return _to_settings(tenant)
