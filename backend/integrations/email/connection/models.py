"""Persistence models for provider-neutral email connections (CF-118).

Two tenant-scoped tables back the feature:

* ``email_connection`` stores a provider/region selection plus a one-way
  SHA-256 digest and an AES-256-GCM ciphertext of the provider credential.
  The plaintext credential is accepted once, on create or rotate, and never
  appears in a read model, log line or audit row.
* ``email_sender_identity`` stores a from address, optional display name and
  reply-to, and the provider-side verification state. A newly registered
  identity is unverified and therefore never send-ready.

The connection table uses a provider enum (``sparkpost`` / ``mailgun``) but
every column stays provider-neutral: no SparkPost API field or Mailgun payload
key is represented here. Region is always recorded explicitly; ``eu`` is the
default because the approved deployment is SparkPost EU (OD-03 / OD-06).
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


class EmailProvider(StrEnum):
    """Provider that can back a tenant's email connection."""

    SPARKPOST = "sparkpost"
    MAILGUN = "mailgun"


class EmailRegion(StrEnum):
    """Deployment region recorded for the provider connection.

    ``EU`` is the approved first deployment (OD-06 restricts residency to the
    EU). ``US`` exists so an explicitly approved future deployment does not
    require a schema change; it is never the default.
    """

    EU = "eu"
    US = "us"


class EmailConnectionStatus(StrEnum):
    """Lifecycle status of a stored email connection."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    DISABLED = "disabled"


class SenderVerificationStatus(StrEnum):
    """Provider-side verification state of a sender identity."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    return [str(member.value) for member in enum_type]


class EmailConnection(Base):
    """Tenant-scoped provider credential and connection state."""

    __tablename__ = "email_connection"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "provider",
            "region",
            name="uq_email_connection_tenant_provider_region",
        ),
        # Target for the tenant-aware composite foreign key on sender identities.
        UniqueConstraint("id", "tenant_id", name="uq_email_connection_id_tenant"),
        Index("ix_email_connection_tenant_id", "tenant_id"),
        CheckConstraint(
            "provider IN ('sparkpost', 'mailgun')",
            name="provider_valid",
        ),
        CheckConstraint("region IN ('eu', 'us')", name="region_valid"),
        CheckConstraint(
            "status IN ('unverified', 'verified', 'disabled')",
            name="status_valid",
        ),
        CheckConstraint("credential_digest <> ''", name="credential_digest_present"),
        CheckConstraint("credential_ciphertext <> ''", name="credential_ciphertext_present"),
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
    provider: Mapped[EmailProvider] = mapped_column(
        Enum(
            EmailProvider,
            native_enum=False,
            values_callable=_enum_values,
            length=16,
            name="email_provider",
        ),
        nullable=False,
    )
    region: Mapped[EmailRegion] = mapped_column(
        Enum(
            EmailRegion,
            native_enum=False,
            values_callable=_enum_values,
            length=2,
            name="email_region",
        ),
        nullable=False,
        server_default=text("'eu'"),
    )
    status: Mapped[EmailConnectionStatus] = mapped_column(
        Enum(
            EmailConnectionStatus,
            native_enum=False,
            values_callable=_enum_values,
            length=16,
            name="email_connection_status",
        ),
        nullable=False,
        server_default=text("'unverified'"),
    )
    credential_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    credential_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class EmailSenderIdentity(Base):
    """Tenant-scoped sender identity belonging to one email connection."""

    __tablename__ = "email_sender_identity"
    __table_args__ = (
        ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["email_connection.id", "email_connection.tenant_id"],
            name="fk_email_sender_identity_connection_id_email_connection",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id",
            "from_address",
            name="uq_email_sender_identity_tenant_from_address",
        ),
        Index("ix_email_sender_identity_tenant_id", "tenant_id"),
        Index("ix_email_sender_identity_connection_id", "connection_id"),
        CheckConstraint("from_address <> ''", name="from_address_present"),
        CheckConstraint("domain <> ''", name="domain_present"),
        CheckConstraint(
            "verification_status IN ('unverified', 'verified', 'failed')",
            name="verification_status_valid",
        ),
        CheckConstraint(
            "(verification_status = 'verified' AND verified_at IS NOT NULL)"
            " OR (verification_status <> 'verified' AND verified_at IS NULL)",
            name="verification_timestamp_consistent",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    connection_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    from_address: Mapped[str] = mapped_column(String(320), nullable=False)
    from_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reply_to: Mapped[str | None] = mapped_column(String(320), nullable=True)
    domain: Mapped[str] = mapped_column(String(255), nullable=False)
    verification_status: Mapped[SenderVerificationStatus] = mapped_column(
        Enum(
            SenderVerificationStatus,
            native_enum=False,
            values_callable=_enum_values,
            length=16,
            name="email_sender_verification_status",
        ),
        nullable=False,
        server_default=text("'unverified'"),
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verification_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


__all__ = [
    "EmailConnection",
    "EmailConnectionStatus",
    "EmailProvider",
    "EmailRegion",
    "EmailSenderIdentity",
    "SenderVerificationStatus",
]
