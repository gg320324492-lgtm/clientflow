"""Contact identity model (CF-020).

A ``Contact`` is a person/company identity. It is not an enquiry and it is not
merged with ``Lead``: one contact may raise many separate leads over time.
``ContactIdentifier`` stores normalized email/phone/external identifiers in
tenant scope. Identifier collisions are a matching concern (reviewed later),
so the lookup index is deliberately non-unique.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class ContactIdentifierType(StrEnum):
    """Identifier kinds allowed on a contact."""

    EMAIL = "email"
    PHONE = "phone"
    EXTERNAL_ID = "external_id"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


class Contact(Base):
    """Person or company identity inside one tenant."""

    __tablename__ = "contact"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_contact_tenant_id_id"),
        Index("ix_contact_tenant_created_at", "tenant_id", "created_at"),
        # OD-05 soft deletes: only purged rows are indexed.
        Index(
            "ix_contact_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
        CheckConstraint("display_name <> ''", name="display_name_present"),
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
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    # OD-05: ``NULL`` means the contact is live. Deactivating a contact also
    # hides every lead that belongs to it (see the inbox read path).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Why the row was hidden from read paths (``"retention"`` / ``"dsr"``).
    #: No personal data; see OD-05a and OD-05c.
    deleted_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class ContactIdentifier(Base):
    """Normalized identifier attached to one contact.

    ``(tenant_id, contact_id)`` is a composite foreign key, so an identifier
    can never point at a contact owned by another tenant.
    """

    __tablename__ = "contact_identifier"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_contact_identifier_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contact.tenant_id", "contact.id"],
            name="fk_contact_identifier_tenant_contact",
            ondelete="CASCADE",
        ),
        Index(
            "ix_contact_identifier_lookup",
            "tenant_id",
            "identifier_type",
            "normalized_value",
        ),
        Index("ix_contact_identifier_tenant_contact", "tenant_id", "contact_id"),
        CheckConstraint("normalized_value <> ''", name="normalized_value_present"),
        CheckConstraint(
            "identifier_type IN ('email', 'phone', 'external_id')",
            name="identifier_type_valid",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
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
    contact_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    identifier_type: Mapped[ContactIdentifierType] = mapped_column(
        Enum(
            ContactIdentifierType,
            native_enum=False,
            length=20,
            name="contact_identifier_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    normalized_value: Mapped[str] = mapped_column(String(320), nullable=False)
    source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
