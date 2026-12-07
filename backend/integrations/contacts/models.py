"""CRM 外部联系人映射表（CF-033）。

这张表是「ClientFlow 联系人」与「CRM 侧稳定外部记录」之间的唯一映射：

* ``(tenant_id, provider, contact_id)`` 唯一，保证同一联系人在同一 provider
  下只对应一条外部记录；
* ``(tenant_id, provider, external_contact_id)`` 唯一，防止两个联系人争用
  同一条外部记录；
* ``(tenant_id, contact_id)`` 复合外键指向 ``contact``，跨租户引用在数据库
  层直接失败；
* ``(tenant_id, last_operation_id)`` 复合外键指向 ``external_operation``，
  每条映射都能追溯到通过台账完成的写入。

表内不保存姓名、邮箱、电话或自定义字段内容，只保存不透明的外部 ID 与
映射版本，避免在 CRM 之外再造一份 PII 副本。
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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


class CrmContactRecord(Base):
    """ClientFlow 联系人与 CRM 外部记录之间的租户级映射。"""

    __tablename__ = "crm_contact_record"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "provider",
            "external_contact_id",
            name="uq_crm_contact_record_external",
        ),
        UniqueConstraint(
            "tenant_id",
            "provider",
            "contact_id",
            name="uq_crm_contact_record_contact",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contact.tenant_id", "contact.id"],
            name="fk_crm_contact_record_tenant_contact",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "last_operation_id"],
            ["external_operation.tenant_id", "external_operation.id"],
            name="fk_crm_contact_record_tenant_operation",
            ondelete="CASCADE",
        ),
        CheckConstraint("provider <> ''", name="provider_present"),
        CheckConstraint("external_contact_id <> ''", name="external_contact_id_present"),
        CheckConstraint("mapping_version <> ''", name="mapping_version_present"),
        Index("ix_crm_contact_record_tenant_provider", "tenant_id", "provider"),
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
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    external_contact_id: Mapped[str] = mapped_column(String(200), nullable=False)
    mapping_version: Mapped[str] = mapped_column(String(40), nullable=False)
    last_operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
