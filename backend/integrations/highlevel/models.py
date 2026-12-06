"""Persistence model for a GoHighLevel PIT connection (CF-032).

Credential handling mirrors the CF-105 webhook endpoint precedent:

- ``token_digest`` is a one-way SHA-256 digest, used for duplicate detection
  and integrity checks. It can never be turned back into the token.
- ``token_ciphertext`` is the AES-256-GCM ciphertext produced by
  :class:`backend.shared.security.secret_box.SecretBox` with the
  ``integration-token`` purpose. The plaintext token never reaches this table,
  an audit row, a log line or an API response.
- Rotation keeps the previous ciphertext only for an explicit, bounded overlap
  window, then clears it. Revocation clears every credential column at once so
  the connection fails immediately.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class HighLevelAuthMode(StrEnum):
    """Credential form accepted by the HighLevel API.

    Both forms travel as ``Authorization: Bearer <token>``. ``PIT`` is the
    selected, read-first M3a path; ``BEARER`` exists so a future approved
    credential provider can reuse the same storage without a schema change.
    """

    PIT = "pit"
    BEARER = "bearer"


class HighLevelConnectionStatus(StrEnum):
    """Lifecycle status of a stored connection."""

    ACTIVE = "active"
    REVOKED = "revoked"


class HighLevelHealthStatus(StrEnum):
    """Result of the most recent synthetic or live connection test."""

    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    FAILING = "failing"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    return [str(member.value) for member in enum_type]


class HighLevelConnection(Base):
    """Tenant- and location-scoped GoHighLevel connection."""

    __tablename__ = "highlevel_connection"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "location_id",
            name="uq_highlevel_connection_tenant_location",
        ),
        # Target for the tenant-aware composite foreign key on the audit table.
        UniqueConstraint("id", "tenant_id", name="uq_highlevel_connection_id_tenant"),
        Index("ix_highlevel_connection_tenant_id", "tenant_id"),
        CheckConstraint("location_id <> ''", name="location_present"),
        CheckConstraint("auth_mode IN ('pit', 'bearer')", name="auth_mode_valid"),
        CheckConstraint("status IN ('active', 'revoked')", name="status_valid"),
        CheckConstraint(
            "health_status IN ('unknown', 'healthy', 'degraded', 'failing')",
            name="health_status_valid",
        ),
        CheckConstraint(
            "(status = 'active' AND token_digest IS NOT NULL"
            " AND token_ciphertext IS NOT NULL)"
            " OR (status = 'revoked' AND token_digest IS NULL"
            " AND token_ciphertext IS NULL AND previous_token_digest IS NULL"
            " AND previous_token_ciphertext IS NULL"
            " AND previous_token_overlap_expires_at IS NULL)",
            name="credential_material_matches_status",
        ),
        CheckConstraint(
            "(previous_token_digest IS NULL AND previous_token_ciphertext IS NULL"
            " AND previous_token_overlap_expires_at IS NULL)"
            " OR (previous_token_digest IS NOT NULL"
            " AND previous_token_ciphertext IS NOT NULL"
            " AND previous_token_overlap_expires_at IS NOT NULL)",
            name="previous_credential_complete",
        ),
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
    location_id: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    auth_mode: Mapped[HighLevelAuthMode] = mapped_column(
        Enum(
            HighLevelAuthMode,
            native_enum=False,
            length=20,
            name="highlevel_connection_auth_mode",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'pit'"),
    )
    token_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    previous_token_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_token_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_token_overlap_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[HighLevelConnectionStatus] = mapped_column(
        Enum(
            HighLevelConnectionStatus,
            native_enum=False,
            length=20,
            name="highlevel_connection_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'active'"),
    )
    health_status: Mapped[HighLevelHealthStatus] = mapped_column(
        Enum(
            HighLevelHealthStatus,
            native_enum=False,
            length=20,
            name="highlevel_connection_health_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'unknown'"),
    )
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Non-sensitive error category from the provider-neutral taxonomy, never a
    # provider message or token material.
    last_test_error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    token_issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rotation_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HighLevelConnectionAudit(Base):
    """Append-only connection lifecycle audit.

    ``detail`` only carries non-sensitive metadata (counts, status names and a
    secret-expiry timestamp). It never carries a token, digest or ciphertext.
    """

    __tablename__ = "highlevel_connection_audit"
    __table_args__ = (
        ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["highlevel_connection.id", "highlevel_connection.tenant_id"],
            name="fk_highlevel_connection_audit_connection_tenant",
            ondelete="CASCADE",
        ),
        Index(
            "ix_highlevel_connection_audit_tenant_connection",
            "tenant_id",
            "connection_id",
        ),
        CheckConstraint(
            "action IN ('created', 'rotated', 'revoked', 'tested', 'updated')",
            name="action_valid",
        ),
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
    connection_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
