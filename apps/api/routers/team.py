"""Team and role management for the active workspace (CF-158, CF-159).

Tenant scope always comes from the server-derived ``TenantContext``; a
``membership_id`` in the path is only accepted when it belongs to that tenant.
Existing memberships are managed here, and invitations create new ones in the
``invited`` state. Ownership transfer remains a separate flow.

Invitations do not send email: this version only records the invitation and
relies on the existing "pre-provisioned user + first login binds by email"
onboarding path. No token or link is generated.
"""

import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator, model_validator
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    User,
    UserStatus,
)

router = APIRouter(prefix="/api/v1/settings/team", tags=["team"])

require_team_read = require_permission(Permission.TEAM_READ)
require_team_manage = require_permission(Permission.TEAM_MANAGE)

_ROLE_RANK = case(
    (Membership.role == MembershipRole.OWNER, 0),
    (Membership.role == MembershipRole.ADMIN, 1),
    (Membership.role == MembershipRole.OPERATOR, 2),
    else_=3,
)


class TeamMember(BaseModel):
    """One membership of the active workspace, joined with its user identity.

    Credentials, authentication subjects and session data never appear here.
    """

    membership_id: UUID
    user_id: UUID
    email: str
    display_name: str | None
    role: MembershipRole
    status: MembershipStatus
    created_at: datetime


class TeamMemberListResponse(BaseModel):
    """All memberships of the active workspace."""

    items: list[TeamMember]


class UpdateTeamMemberRequest(BaseModel):
    """Role and/or lifecycle status change for one membership.

    ``role=owner`` is rejected by the handler: ownership transfer follows a
    dedicated, explicit flow. ``status=invited`` is likewise not settable here.
    """

    role: MembershipRole | None = None
    status: MembershipStatus | None = None

    @model_validator(mode="after")
    def _require_at_least_one_field(self) -> "UpdateTeamMemberRequest":
        if self.role is None and self.status is None:
            raise ValueError("At least one of role or status is required.")
        return self


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_EMAIL_MAX_LENGTH = 320
_DISPLAY_NAME_MAX_LENGTH = 200


class InviteTeamMemberRequest(BaseModel):
    """Invite one person to the active workspace (CF-159).

    The email is trimmed and lower-cased before it reaches the handler. A
    display name is optional and defaults to the email's local part.
    ``role=owner`` is rejected by the handler: ownership transfer is separate.
    """

    email: str
    display_name: str | None = None
    role: MembershipRole

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        email = value.strip().lower()
        if len(email) > _EMAIL_MAX_LENGTH:
            raise ValueError(f"Email must be at most {_EMAIL_MAX_LENGTH} characters.")
        if not _EMAIL_PATTERN.match(email):
            raise ValueError("Email must be a valid email address.")
        return email

    @field_validator("display_name", mode="before")
    @classmethod
    def _normalize_display_name(cls, value: object) -> object:
        if value is None or not isinstance(value, str):
            return value
        name = value.strip()
        if len(name) > _DISPLAY_NAME_MAX_LENGTH:
            raise ValueError(f"Display name must be at most {_DISPLAY_NAME_MAX_LENGTH} characters.")
        return name or None

    @model_validator(mode="after")
    def _default_display_name(self) -> "InviteTeamMemberRequest":
        if self.display_name is None:
            local_part = self.email.split("@", 1)[0]
            self.display_name = local_part[:_DISPLAY_NAME_MAX_LENGTH]
        return self


def _team_member(membership: Membership, user: User) -> TeamMember:
    return TeamMember(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=membership.role,
        status=membership.status,
        created_at=membership.created_at,
    )


@router.get("", response_model=TeamMemberListResponse, summary="List team members")
async def list_team_members(
    authz: Annotated[AuthorizationService, Depends(require_team_read)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> TeamMemberListResponse:
    result = await db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.tenant_id == authz.context.tenant_id)
        .order_by(_ROLE_RANK, User.email.asc())
    )
    return TeamMemberListResponse(
        items=[_team_member(membership, user) for membership, user in result.all()]
    )


def _membership_conflict(membership: Membership) -> ApiProblem:
    """Map an existing membership to the invitation conflict it represents."""
    if membership.status is MembershipStatus.INVITED:
        return ApiProblem(
            status_code=409,
            code="invitation_exists",
            detail="An invitation for this email is already pending.",
        )
    return ApiProblem(
        status_code=409,
        code="member_exists",
        detail="This email already belongs to a workspace member.",
    )


async def _create_invitation(
    db: AsyncSession,
    tenant_id: UUID,
    request: InviteTeamMemberRequest,
) -> TeamMember:
    """Create the user (if needed) and an invited membership in one transaction."""
    # Lock the global user row when it exists so concurrent invitations of the
    # same email serialize; a brand-new user is protected by
    # ``uq_app_user_email`` and the retry in the route handler.
    user = await db.scalar(
        select(User).where(func.lower(User.email) == request.email).with_for_update()
    )
    if user is not None:
        if user.status is UserStatus.DISABLED:
            raise ApiProblem(
                status_code=409,
                code="user_disabled",
                detail="This user account is disabled.",
            )
        membership = await db.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user.id,
            )
        )
        if membership is not None:
            raise _membership_conflict(membership)
    else:
        user = User(
            email=request.email,
            display_name=request.display_name,
            auth_subject=None,
            status=UserStatus.ACTIVE,
        )
        db.add(user)
        await db.flush()

    membership = Membership(
        tenant_id=tenant_id,
        user_id=user.id,
        role=request.role,
        status=MembershipStatus.INVITED,
    )
    db.add(membership)
    await db.flush()
    await db.refresh(membership)
    await db.commit()
    return _team_member(membership, user)


@router.post(
    "/invitations",
    dependencies=[Depends(require_csrf)],
    response_model=TeamMember,
    status_code=201,
    summary="Invite a member to the active workspace",
)
async def invite_team_member(
    request: InviteTeamMemberRequest,
    authz: Annotated[AuthorizationService, Depends(require_team_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> TeamMember:
    """Record an invitation without sending email or issuing a token.

    The invited user is pre-provisioned; the existing first-login flow binds
    their identity provider subject once their email matches.
    """
    if request.role is MembershipRole.OWNER:
        raise ApiProblem(
            status_code=422,
            code="owner_role_requires_transfer",
            detail="Ownership transfer uses a dedicated flow.",
        )

    for _attempt in range(2):
        try:
            return await _create_invitation(db, authz.context.tenant_id, request)
        except IntegrityError:
            # A concurrent request created the same user or membership. The
            # retry re-reads the winner's committed state and maps it to the
            # matching 409; a second failure means the row exists either way.
            await db.rollback()

    raise ApiProblem(
        status_code=409,
        code="invitation_exists",
        detail="The invitation could not be created because of a concurrent change.",
    )


@router.patch(
    "/{membership_id}",
    dependencies=[Depends(require_csrf)],
    response_model=TeamMember,
    summary="Update one team member's role or status",
)
async def update_team_member(
    membership_id: UUID,
    request: UpdateTeamMemberRequest,
    authz: Annotated[AuthorizationService, Depends(require_team_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> TeamMember:
    if request.role is MembershipRole.OWNER:
        raise ApiProblem(
            status_code=422,
            code="owner_role_requires_transfer",
            detail="Ownership transfer uses a dedicated flow.",
        )
    if request.status is MembershipStatus.INVITED:
        raise ApiProblem(
            status_code=422,
            code="invalid_status",
            detail="Only active or suspended status can be set here.",
        )

    # Serialize team mutations within the tenant: the write below reads the
    # active-owner count, so without a lock two concurrent suspensions of the
    # last two owners could both observe a count of 2 and both succeed.
    # Locking every membership row in a stable id order makes concurrent
    # team PATCHes queue behind each other and avoids lock-order deadlocks.
    locked = await db.execute(
        select(Membership)
        .where(Membership.tenant_id == authz.context.tenant_id)
        .order_by(Membership.id)
        .with_for_update()
    )
    membership = next(
        (row for row in locked.scalars() if row.id == membership_id),
        None,
    )
    if membership is None:
        raise ApiProblem(
            status_code=404,
            code="membership_not_found",
            detail="The membership does not exist in this workspace.",
        )
    user = await db.get(User, membership.user_id)
    assert user is not None

    if membership.user_id == authz.context.user_id:
        raise ApiProblem(
            status_code=409,
            code="cannot_modify_self",
            detail="You cannot change your own membership.",
        )
    if membership.role is MembershipRole.OWNER and request.role is not None:
        raise ApiProblem(
            status_code=409,
            code="owner_role_immutable",
            detail="The owner role can only change through ownership transfer.",
        )
    if (
        request.status is MembershipStatus.SUSPENDED
        and membership.role is MembershipRole.OWNER
        and membership.status is MembershipStatus.ACTIVE
    ):
        active_owners = await db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.tenant_id == authz.context.tenant_id,
                Membership.role == MembershipRole.OWNER,
                Membership.status == MembershipStatus.ACTIVE,
            )
        )
        if (active_owners or 0) <= 1:
            raise ApiProblem(
                status_code=409,
                code="last_owner",
                detail="The last active owner cannot be suspended.",
            )

    if request.role is not None:
        membership.role = request.role
    if request.status is not None:
        membership.status = request.status
    await db.commit()

    return _team_member(membership, user)
