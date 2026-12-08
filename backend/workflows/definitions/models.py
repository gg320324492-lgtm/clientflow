"""Persistence models for workflow definitions and immutable versions (CF-040).

Design rules from ADR-006 and the V0.2.1 ERD:

* A logical ``workflow_definition`` owns many ``workflow_version`` rows.
* A version is immutable after publication. Until then its graph is an
  editable draft buffer (OD-23); a rollback only changes which published
  version is active.
* Every row is tenant-owned. Composite, tenant-aware foreign keys make a
  cross-tenant reference fail at the database, not only in application code.
* ``graph_json`` is a versioned JSONB snapshot. Query-critical identity
  columns (``tenant_id``, ``workflow_id``, ``version_number``, ``status``,
  ``checksum``) stay normalized.
* ``workflow_definition_audit`` is append-only and records publish/rollback
  operations without storing credentials or customer data.

Nothing in this module executes a workflow. Execution, the step state
machine, typed node registry and pause semantics belong to later M4 cards.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class WorkflowDefinitionStatus(StrEnum):
    """Automation definition state from V0.2.1 §11.

    A definition is ``draft`` until one of its versions is published. Runtime
    pause/resume changes ``paused``/``active`` in a later card; this model only
    stores the field and the version pointers.
    """

    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    DEACTIVATED = "deactivated"


class WorkflowVersionStatus(StrEnum):
    """Version lifecycle. Only a draft may transition to ``published``."""

    DRAFT = "draft"
    PUBLISHED = "published"


class WorkflowDefinitionAuditAction(StrEnum):
    """Audited configuration events for a definition."""

    CREATED = "created"
    DRAFT_CREATED = "draft_created"
    PUBLISHED = "published"
    ROLLED_BACK = "rolled_back"
    # CF-113 automation pause. Appended only; existing actions keep their
    # meaning and the migration widens the check constraint.
    PAUSED = "paused"
    RESUMED = "resumed"
    # CF-091A draft editing. A draft's graph can now be replaced in place;
    # the action widens the same check constraint in migration 0029.
    DRAFT_UPDATED = "draft_updated"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


_DEFINITION_STATUS_LIST = ", ".join(f"'{value.value}'" for value in WorkflowDefinitionStatus)
_VERSION_STATUS_LIST = ", ".join(f"'{value.value}'" for value in WorkflowVersionStatus)
_AUDIT_ACTION_LIST = ", ".join(f"'{value.value}'" for value in WorkflowDefinitionAuditAction)


class WorkflowDefinition(Base):
    """The logical automation owned by one tenant."""

    __tablename__ = "workflow_definition"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key", name="uq_workflow_definition_tenant_key"),
        # Target for the tenant-aware composite FKs from versions and audit.
        UniqueConstraint("tenant_id", "id", name="uq_workflow_definition_tenant_id"),
        # ``active_version_id`` points at a published version. The composite FK
        # is added with ALTER because definitions and versions reference each
        # other; ``use_alter`` keeps ``create_all`` and Alembic consistent.
        ForeignKeyConstraint(
            ["tenant_id", "active_version_id"],
            ["workflow_version.tenant_id", "workflow_version.id"],
            name="fk_workflow_definition_active_version",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        CheckConstraint("key <> ''", name="key_present"),
        CheckConstraint("name <> ''", name="name_present"),
        CheckConstraint(
            f"status IN ({_DEFINITION_STATUS_LIST})",
            name="status_valid",
        ),
        Index("ix_workflow_definition_tenant_status", "tenant_id", "status"),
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
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[WorkflowDefinitionStatus] = mapped_column(
        Enum(
            WorkflowDefinitionStatus,
            native_enum=False,
            length=24,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=WorkflowDefinitionStatus.DRAFT,
        server_default=WorkflowDefinitionStatus.DRAFT.value,
    )
    # The published version new runs will use. No workflow run exists yet.
    active_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class WorkflowVersion(Base):
    """One graph snapshot of a workflow, editable only before publication.

    While ``draft``, ``graph_json`` and ``checksum`` may be replaced in place
    (OD-23); identity columns never change. Publication sets the publication
    fields, after which the service and the database trigger refuse every
    mutation. Rollback never edits a version; it repoints the definition.
    """

    __tablename__ = "workflow_version"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "workflow_id",
            "version_number",
            name="uq_workflow_version_tenant_workflow_number",
        ),
        # Target for the definition's active_version_id composite FK.
        UniqueConstraint("tenant_id", "id", name="uq_workflow_version_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_workflow_version_definition",
            ondelete="CASCADE",
        ),
        CheckConstraint("version_number > 0", name="version_number_positive"),
        CheckConstraint(
            f"status IN ({_VERSION_STATUS_LIST})",
            name="status_valid",
        ),
        # Drafts have no publication data; published versions always do.
        CheckConstraint(
            "(status = 'draft' AND published_at IS NULL AND published_by IS NULL)"
            " OR (status = 'published' AND published_at IS NOT NULL"
            " AND published_by IS NOT NULL)",
            name="publication_matches_status",
        ),
        CheckConstraint("length(checksum) = 64", name="checksum_sha256"),
        Index("ix_workflow_version_tenant_workflow_status", "tenant_id", "workflow_id", "status"),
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
    workflow_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Versioned graph snapshot. Query-critical identity fields are normalized
    # in sibling columns; the graph itself is opaque to this card.
    graph_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # SHA-256 of the canonical JSON graph, computed by the service.
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[WorkflowVersionStatus] = mapped_column(
        Enum(
            WorkflowVersionStatus,
            native_enum=False,
            length=16,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=WorkflowVersionStatus.DRAFT,
        server_default=WorkflowVersionStatus.DRAFT.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )


class WorkflowDefinitionAudit(Base):
    """Append-only audit trail for definition/version configuration changes.

    Rows are only inserted. The table records who changed which version and
    never stores graph content, credentials or customer data.
    """

    __tablename__ = "workflow_definition_audit"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_workflow_definition_audit_definition",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"action IN ({_AUDIT_ACTION_LIST})",
            name="action_valid",
        ),
        Index("ix_workflow_definition_audit_tenant_workflow", "tenant_id", "workflow_id"),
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
    workflow_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action: Mapped[WorkflowDefinitionAuditAction] = mapped_column(
        Enum(
            WorkflowDefinitionAuditAction,
            native_enum=False,
            length=20,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
    )
    from_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    to_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
