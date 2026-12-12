"""Read-only follow-up policy settings (CF-162).

The communication policy engine already stores versioned jurisdiction rules and
uses them in the send gate. This route is the operator-facing read side: it
returns the version that is active **now** and its rules. It never invents a
default policy — if no version is effective, the response says so and the send
gate continues to block.

The active version is selected with the database clock (``func.now()``); the
application clock is never used for the "is it effective yet" comparison.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from backend.communication.models import CommunicationChannel, MessagePurpose
from backend.communication.service import (
    load_active_policy_version,
    load_jurisdiction_rules,
)
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService

router = APIRouter(tags=["follow-up"])

require_settings_read = require_permission(Permission.SETTINGS_READ)


class FollowUpRuleItem(BaseModel):
    """One jurisdiction rule of the active policy version."""

    rule_id: str
    jurisdiction: str
    channel: CommunicationChannel
    message_purpose: MessagePurpose
    allowed: bool
    allowed_start_local_time: time | None = None
    allowed_end_local_time: time | None = None
    timezone_name: str
    local_utc_offset_minutes: int
    frequency_limit_per_window: int
    frequency_window_hours: int
    basis_note: str


class FollowUpPolicyResponse(BaseModel):
    """The active policy version and its rules, or an explicit empty state."""

    policy_version: str | None = None
    description: str | None = None
    rules_hash: str | None = None
    effective_from: datetime | None = None
    rules: list[FollowUpRuleItem]


@router.get(
    "/api/v1/settings/follow-up",
    response_model=FollowUpPolicyResponse,
    summary="Read the active follow-up policy (CF-162)",
)
async def read_follow_up_policy(
    authz: Annotated[AuthorizationService, Depends(require_settings_read)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> FollowUpPolicyResponse:
    """Return the policy version effective at the database's current time.

    Tenant scope comes from the server-derived context only. No effective
    version is a normal state: the response carries nulls and an empty rule
    list, and the UI tells the operator that sending is blocked.
    """
    now = await db.scalar(select(func.now()))
    # PostgreSQL ``now()`` always returns a value; the assertion narrows the
    # SQLAlchemy ``Any`` for the service's aware-datetime contract.
    assert now is not None
    version = await load_active_policy_version(
        db,
        tenant_id=authz.context.tenant_id,
        at=now,
    )
    if version is None:
        return FollowUpPolicyResponse(rules=[])

    rules = await load_jurisdiction_rules(
        db,
        tenant_id=authz.context.tenant_id,
        policy_version=version.policy_version,
    )
    return FollowUpPolicyResponse(
        policy_version=version.policy_version,
        description=version.description,
        rules_hash=version.rules_hash,
        effective_from=version.effective_from,
        rules=[
            FollowUpRuleItem(
                rule_id=rule.rule_id,
                jurisdiction=rule.jurisdiction,
                channel=rule.channel,
                message_purpose=rule.message_purpose,
                allowed=rule.allowed,
                allowed_start_local_time=rule.allowed_start_local_time,
                allowed_end_local_time=rule.allowed_end_local_time,
                timezone_name=rule.timezone_name,
                local_utc_offset_minutes=rule.local_utc_offset_minutes,
                frequency_limit_per_window=rule.frequency_limit_per_window,
                frequency_window_hours=rule.frequency_window_hours,
                basis_note=rule.basis_note,
            )
            for rule in rules
        ],
    )
