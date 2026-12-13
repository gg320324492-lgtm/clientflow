"""Identity data model: Tenant, User and Membership (CF-010).

This module declares schema only. Authentication, session handling, tenant
context derivation and authorization enforcement belong to CF-011…CF-014.

All timestamps are stored as timezone-aware UTC values; rendering in a
workspace timezone is a presentation concern.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class TenantStatus(StrEnum):
    """Lifecycle of a workspace boundary."""

    ACTIVE = "active"
    SUSPENDED = "suspended"


class UserStatus(StrEnum):
    """Lifecycle of a global identity record."""

    ACTIVE = "active"
    DISABLED = "disabled"


class MembershipRole(StrEnum):
    """Roles defined by ADR-105, from most to least privileged."""

    OWNER = "owner"
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class MembershipStatus(StrEnum):
    """Lifecycle of a user's membership in a tenant."""

    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


class Tenant(Base):
    """Workspace boundary. Every tenant-owned row carries ``tenant_id``."""

    __tablename__ = "tenant"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_tenant_slug"),
        CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="slug_format"),
        CheckConstraint("status IN ('active', 'suspended')", name="status_valid"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'UTC'"))
    locale: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'en'"))
    # CF-168: 可空；未配置为 null。形状由 API 层校验（七个键，null=休息）。
    business_hours: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[TenantStatus] = mapped_column(
        Enum(
            TenantStatus,
            native_enum=False,
            length=20,
            name="tenant_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'active'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class User(Base):
    """Global identity, independent of any tenant.

    ``user`` is reserved in PostgreSQL, so the table is named ``app_user``.
    ``auth_subject`` stays nullable until CF-011 wires an identity provider.
    """

    __tablename__ = "app_user"
    __table_args__ = (
        UniqueConstraint("email", name="uq_app_user_email"),
        UniqueConstraint("auth_subject", name="uq_app_user_auth_subject"),
        CheckConstraint("status IN ('active', 'disabled')", name="status_valid"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    auth_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[UserStatus] = mapped_column(
        Enum(
            UserStatus,
            native_enum=False,
            length=20,
            name="user_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'active'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Membership(Base):
    """A user's role within one tenant.

    ``(tenant_id, user_id)`` is unique: one membership per tenant/user pair.
    Membership rows are tenant-owned and disappear with their tenant or user.
    """

    __tablename__ = "membership"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
        # Composite key target for tenant-aware foreign keys added by CF-020.
        UniqueConstraint("tenant_id", "id", name="uq_membership_tenant_id_id"),
        CheckConstraint("role IN ('owner', 'admin', 'operator', 'viewer')", name="role_valid"),
        CheckConstraint("status IN ('invited', 'active', 'suspended')", name="status_valid"),
        Index("ix_membership_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[MembershipRole] = mapped_column(
        Enum(
            MembershipRole,
            native_enum=False,
            length=20,
            name="membership_role",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    status: Mapped[MembershipStatus] = mapped_column(
        Enum(
            MembershipStatus,
            native_enum=False,
            length=20,
            name="membership_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'invited'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
