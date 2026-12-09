"""Webhook endpoint configuration (CF-021, extended by CF-105).

The row is the server-side source of truth for *which tenant* an inbound
endpoint belongs to. A request body can never select or override its tenant.

Credential storage choices (see ADR-109 and the WP6 threat model §4.5):

- ``bearer_token``: only a SHA-256 digest is stored. The raw token is shown
  once at creation/rotation time by the lifecycle API (CF-105).
- ``hmac_sha256``: verification requires the original signing key, so CF-105
  stores it AES-256-GCM encrypted (``signing_secret_ciphertext``). Legacy rows
  may still reference a process-environment secret through
  ``signing_secret_ref``; that resolver path remains supported.

Rotation may keep the previous credential valid for an explicit overlap window
(``previous_*`` columns). Revocation sets ``status='revoked'`` and clears all
credential material so the key fails immediately.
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


class WebhookAuthMode(StrEnum):
    """How an endpoint authenticates an inbound delivery."""

    BEARER_TOKEN = "bearer_token"
    HMAC_SHA256 = "hmac_sha256"


class WebhookIdempotencyMode(StrEnum):
    """Where the stable source event identity comes from (CF-119)."""

    HEADER = "header"
    PAYLOAD_FIELD = "payload_field"


class WebhookEndpointStatus(StrEnum):
    """Operational status of an endpoint."""

    ACTIVE = "active"
    REVOKED = "revoked"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    return [str(member.value) for member in enum_type]


class WebhookEndpoint(Base):
    """Tenant-owned inbound webhook configuration."""

    __tablename__ = "webhook_endpoint"
    __table_args__ = (
        UniqueConstraint("endpoint_key", name="uq_webhook_endpoint_endpoint_key"),
        Index("ix_webhook_endpoint_tenant_id", "tenant_id"),
        Index("ix_webhook_endpoint_workflow_definition", "workflow_definition_id"),
        # CF-130: the binding is tenant-consistent by construction. A definition
        # from another tenant cannot be referenced even by a direct SQL write;
        # the API check is convenience, not the guarantee. ``ON DELETE SET
        # NULL`` names the single nullable column so the necessarily present
        # ``tenant_id`` is left untouched when a definition is deleted.
        ForeignKeyConstraint(
            ["tenant_id", "workflow_definition_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_webhook_endpoint_tenant_workflow_definition",
            ondelete="SET NULL (workflow_definition_id)",
        ),
        CheckConstraint("endpoint_key <> ''", name="endpoint_key_present"),
        CheckConstraint("source <> ''", name="source_present"),
        CheckConstraint(
            "auth_mode IN ('bearer_token', 'hmac_sha256')",
            name="auth_mode_valid",
        ),
        CheckConstraint(
            "idempotency_mode IN ('header', 'payload_field')",
            name="idempotency_mode_valid",
        ),
        CheckConstraint(
            "status IN ('active', 'revoked')",
            name="status_valid",
        ),
        CheckConstraint(
            "(auth_mode = 'bearer_token' AND token_hash IS NOT NULL)"
            " OR (auth_mode = 'hmac_sha256' AND (signing_secret_ciphertext IS NOT NULL"
            " OR signing_secret_ref IS NOT NULL))",
            name="auth_credentials_present",
        ),
        CheckConstraint(
            "idempotency_mode = 'header'"
            " OR (source_event_id_path IS NOT NULL AND source_event_id_path <> '')",
            name="payload_identity_path_present",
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
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    endpoint_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # CF-130: which automation an accepted delivery should start. ``NULL``
    # keeps the legacy behaviour — ingest only, no run.
    workflow_definition_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    auth_mode: Mapped[WebhookAuthMode] = mapped_column(
        Enum(
            WebhookAuthMode,
            native_enum=False,
            length=20,
            name="webhook_endpoint_auth_mode",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signing_secret_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    signing_secret_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_signing_secret_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_secret_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    idempotency_mode: Mapped[WebhookIdempotencyMode] = mapped_column(
        Enum(
            WebhookIdempotencyMode,
            native_enum=False,
            length=20,
            name="webhook_endpoint_idempotency_mode",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    source_event_id_path: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[WebhookEndpointStatus] = mapped_column(
        Enum(
            WebhookEndpointStatus,
            native_enum=False,
            length=20,
            name="webhook_endpoint_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'active'"),
    )
    created_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebhookEndpointAudit(Base):
    """Append-only lifecycle audit trail (CF-105).

    Records create/rotate/revoke/test actions with the acting membership. The
    ``detail`` JSON column never contains plaintext secrets, only counts and
    an explicit secret-expiry timestamp for rotations.
    """

    __tablename__ = "webhook_endpoint_audit"
    __table_args__ = (
        Index("ix_webhook_endpoint_audit_tenant_id", "tenant_id"),
        Index("ix_webhook_endpoint_audit_endpoint_id", "endpoint_id"),
        CheckConstraint(
            "action IN ('created', 'rotated', 'revoked', 'tested', 'workflow_bound')",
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
    endpoint_id: Mapped[UUID] = mapped_column(
        ForeignKey("webhook_endpoint.id", ondelete="CASCADE"), nullable=False
    )
    actor_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
