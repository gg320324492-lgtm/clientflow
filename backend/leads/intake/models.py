"""Webhook endpoint configuration (CF-021).

The row is the server-side source of truth for *which tenant* an inbound
endpoint belongs to. A request body can never select or override its tenant.

Credential storage choices (see ADR-109 and the WP6 threat model §4.5):

- ``bearer_token``: only a SHA-256 digest is stored. The raw token is shown
  once at creation time by the future lifecycle API (CF-105).
- ``hmac_sha256``: verification requires the original signing key, so the row
  stores an opaque *reference* to a secret resolved from process configuration.
  Encrypted-at-rest storage under an application/KMS key is the CF-032/CF-105
  boundary; no plaintext signing key ever enters the database in CF-021.

The endpoint lifecycle API (create/rotate/revoke) is CF-105. CF-021 only reads
active rows provisioned by that future API or by an operator.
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
            " OR (auth_mode = 'hmac_sha256' AND signing_secret_ref IS NOT NULL)",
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
