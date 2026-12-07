"""追加式的人工复核覆盖记录（CF-054）。

一行表示一次人工覆盖：某位成员对某条 ``needs_review`` 路由决策给出的
最终结论与理由。表只追加，永不更新或删除，因此历史可以被完整还原。

设计要点：

* ``(tenant_id, lead_id, routing_decision_id)`` 复合外键指向
  ``lead_routing_decision (tenant_id, lead_id, id)``，所以覆盖记录不可能
  指向另一个租户的决策，也不可能指向别的线索的决策；
* ``(tenant_id, actor_membership_id)`` 复合外键指向
  ``membership (tenant_id, id)``，因此操作者必须属于同一租户；
* ``original_outcome`` 冗余保存被覆盖决策的原结论，历史查询即使不联表也能
  看到「原结论 → 新结论」；
* ``(tenant_id, lead_id, routing_decision_id)`` 唯一，保证同一条决策最多
  被覆盖一次；重复提交由服务层转成明确的 409，而不是静默覆盖。
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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


class ReviewResolutionOutcome(StrEnum):
    """人工覆盖允许的两种最终结论。"""

    QUALIFIED = "qualified"
    NOT_QUALIFIED = "not_qualified"


class LeadReviewResolution(Base):
    """一次不可变的人工覆盖记录。"""

    __tablename__ = "lead_review_resolution"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "lead_id",
            "routing_decision_id",
            name="uq_lead_review_resolution_decision",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_review_resolution_tenant",
            ondelete="CASCADE",
        ),
        # 覆盖只能指向本租户、本线索的原路由决策。
        ForeignKeyConstraint(
            ["tenant_id", "lead_id", "routing_decision_id"],
            [
                "lead_routing_decision.tenant_id",
                "lead_routing_decision.lead_id",
                "lead_routing_decision.id",
            ],
            name="fk_lead_review_resolution_decision",
            ondelete="CASCADE",
        ),
        # 操作者必须是同租户的 membership；删除成员不应抹掉审计。
        ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_lead_review_resolution_actor",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_lead_review_resolution_tenant_lead_created",
            "tenant_id",
            "lead_id",
            "created_at",
        ),
        CheckConstraint(
            "outcome IN ('qualified', 'not_qualified')",
            name="ck_lead_review_resolution_outcome_valid",
        ),
        CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_lead_review_resolution_reason_present",
        ),
        CheckConstraint(
            "original_outcome IN ('auto_qualified', 'auto_rejected', 'needs_review')",
            name="ck_lead_review_resolution_original_outcome_valid",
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
    lead_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    routing_decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_membership_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    original_outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
