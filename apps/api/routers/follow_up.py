"""Follow-up policy settings: read side plus append-only write (CF-162, CF-164).

The communication policy engine stores versioned jurisdiction rules and uses
them in the send gate. This module exposes the operator-facing endpoints:

* ``GET /api/v1/settings/follow-up`` returns the version that is active
  **now** and its rules. It never invents a default policy — if no version is
  effective, the response says so and the send gate continues to block.
* ``PUT /api/v1/settings/follow-up`` appends one immutable policy version
  (``communication:policy_manage``, Owner only). Versions are append-only:
  there is no update or delete endpoint, and re-submitting an existing version
  answers 409 instead of overwriting history.

The active version is selected with the database clock (``func.now()``); the
application clock is never used for the "is it effective yet" comparison.
Tenant scope always comes from the server-derived authorization context; the
request body cannot choose a different tenant.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from backend.communication.models import (
    CommunicationChannel,
    CommunicationJurisdictionRule,
    CommunicationPolicyVersion,
    MessagePurpose,
)
from backend.communication.policy import JurisdictionRule
from backend.communication.service import (
    PolicyVersionConflictError,
    append_policy_version,
    load_active_policy_version,
    load_jurisdiction_rules,
)
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService

router = APIRouter(tags=["follow-up"])

require_settings_read = require_permission(Permission.SETTINGS_READ)
require_policy_manage = require_permission(Permission.COMMUNICATION_POLICY_MANAGE)


class FollowUpRuleItem(BaseModel):
    """One jurisdiction rule of an active policy version."""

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


class FollowUpPolicyCreateRequest(BaseModel):
    """Append input for one immutable policy version (CF-164).

    ``rules`` must contain at least one entry: an empty rule list would let the
    send gate block everything, so "no rules" must be expressed explicitly with
    ``allowed=false`` rules instead. Rule validation reuses ``JurisdictionRule``
    (paired time window, ranges, non-empty basis note). ``extra="forbid"``
    rejects a caller-supplied ``tenant_id``.
    """

    model_config = ConfigDict(extra="forbid")

    policy_version: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=200)
    effective_from: datetime
    rules: list[JurisdictionRule] = Field(min_length=1)

    @field_validator("effective_from")
    @classmethod
    def _aware_effective_from(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("effective_from must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _basis_note_present(self) -> FollowUpPolicyCreateRequest:
        for rule in self.rules:
            if not rule.basis_note.strip():
                raise ValueError("basis_note must not be blank")
        return self


def _rule_item(rule: JurisdictionRule) -> FollowUpRuleItem:
    return FollowUpRuleItem(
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


def _response(
    *,
    policy_version: str | None = None,
    description: str | None = None,
    rules_hash: str | None = None,
    effective_from: datetime | None = None,
    rules: list[FollowUpRuleItem] | tuple[FollowUpRuleItem, ...] = (),
) -> FollowUpPolicyResponse:
    return FollowUpPolicyResponse(
        policy_version=policy_version,
        description=description,
        rules_hash=rules_hash,
        effective_from=effective_from,
        rules=list(rules),
    )


def _duplicate_scope(
    rules: list[JurisdictionRule],
) -> tuple[str, CommunicationChannel, MessagePurpose] | None:
    """Return the first repeated (jurisdiction, channel, purpose) scope."""

    seen: set[tuple[str, CommunicationChannel, MessagePurpose]] = set()
    for rule in rules:
        scope = (rule.jurisdiction, rule.channel, rule.message_purpose)
        if scope in seen:
            return scope
        seen.add(scope)
    return None


async def _existing_scope_conflicts(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    policy_version: str,
    rules: list[JurisdictionRule],
) -> bool:
    """True when the tenant already stored a rule with one of the submitted scopes."""

    scopes = {(rule.jurisdiction, rule.channel, rule.message_purpose) for rule in rules}
    if not scopes:
        return False
    rows = (
        await session.scalars(
            select(
                CommunicationJurisdictionRule.jurisdiction,
                CommunicationJurisdictionRule.channel,
                CommunicationJurisdictionRule.message_purpose,
            ).where(
                CommunicationJurisdictionRule.tenant_id == tenant_id,
                CommunicationJurisdictionRule.policy_version == policy_version,
            )
        )
    ).all()
    stored = {(row.jurisdiction, row.channel, row.message_purpose) for row in rows}
    return bool(stored & scopes)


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
        rules=[_rule_item(rule) for rule in rules],
    )


@router.put(
    "/api/v1/settings/follow-up",
    dependencies=[Depends(require_csrf)],
    response_model=FollowUpPolicyResponse,
    status_code=201,
    summary="Append an immutable follow-up policy version (CF-164)",
)
async def create_follow_up_policy(
    payload: FollowUpPolicyCreateRequest,
    authz: Annotated[AuthorizationService, Depends(require_policy_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> FollowUpPolicyResponse:
    """Append one immutable policy version and its jurisdiction rules.

    Versions are append-only: re-submitting an existing version answers 409
    ``policy_version_exists``; a repeated rule scope answers 409
    ``duplicate_rule_scope``; invalid fields answer 422. The tenant always
    comes from the session, never from the body. The response is the same read
    model as the GET route, built from the freshly appended version.
    """
    tenant_id = authz.context.tenant_id

    existing_version = await db.scalar(
        select(CommunicationPolicyVersion.id).where(
            CommunicationPolicyVersion.tenant_id == tenant_id,
            CommunicationPolicyVersion.policy_version == payload.policy_version,
        )
    )
    if existing_version is not None:
        raise ApiProblem(
            status_code=409,
            code="policy_version_exists",
            detail="This policy version already exists; append a new version instead.",
        )

    if _duplicate_scope(payload.rules) is not None:
        raise ApiProblem(
            status_code=409,
            code="duplicate_rule_scope",
            detail="Two rules share the same jurisdiction, channel and purpose.",
        )
    if await _existing_scope_conflicts(
        db,
        tenant_id=tenant_id,
        policy_version=payload.policy_version,
        rules=payload.rules,
    ):
        raise ApiProblem(
            status_code=409,
            code="duplicate_rule_scope",
            detail="A rule with the same jurisdiction, channel and purpose already exists.",
        )

    try:
        version = await append_policy_version(
            db,
            tenant_id=tenant_id,
            policy_version=payload.policy_version,
            description=payload.description,
            effective_from=payload.effective_from,
            rules=tuple(payload.rules),
            created_by_membership_id=authz.context.membership_id,
        )
    except PolicyVersionConflictError:
        raise ApiProblem(
            status_code=409,
            code="policy_version_exists",
            detail="This policy version already exists; append a new version instead.",
        ) from None
    except IntegrityError:
        raise ApiProblem(
            status_code=409,
            code="duplicate_rule_scope",
            detail="A rule with the same jurisdiction, channel and purpose already exists.",
        ) from None

    await db.commit()

    rules = await load_jurisdiction_rules(
        db,
        tenant_id=tenant_id,
        policy_version=version.policy_version,
    )
    return _response(
        policy_version=version.policy_version,
        description=version.description,
        rules_hash=version.rules_hash,
        effective_from=version.effective_from,
        rules=[_rule_item(rule) for rule in rules],
    )
