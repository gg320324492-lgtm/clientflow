"""通信许可证据与不可改写策略版本（CF-060）。

三张表构成 M6 的判定基础：

``communication_permission_evidence``
    追加式证据日志。每行记录「某个收件人在某个渠道、某种消息目的下，在某个
    时刻的状态」。状态只有 ``granted`` / ``revoked`` / ``unknown`` 三种；
    撤销通过**新增一条 revoked 记录**表达，绝不更新旧行。表上没有
    ``updated_at``，数据库触发器拒绝一切 UPDATE / DELETE。

``communication_policy_version``
    不可改写的策略版本。``rules_hash`` 是规范化规则 JSON 的 SHA-256。
    写入后只能追加新版本，不能覆盖旧版本；触发器同样拒绝 UPDATE / DELETE。

``communication_jurisdiction_rule``
    某个策略版本下、某个司法管辖区 + 渠道 + 消息目的的一条允许规则。
    规则行通过 ``(tenant_id, policy_version)`` 复合外键归属于策略版本，
    因此历史版本始终能还原出当时的完整规则集合。

所有表都带 ``tenant_id``，并通过复合外键或 ``tenant`` 外键保证租户一致性。
本模块不存储邮件正文、提示词或任何证据原文；``evidence_ref`` 只是指向
外部证据系统的不透明引用，可以安全地出现在日志中。
"""

from datetime import datetime, time
from enum import Enum as PyEnum
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Time,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.communication.providers import provider_check_sql
from backend.shared.database.base import Base


class CommunicationChannel(StrEnum):
    """首期只支持 email；后续渠道必须先加入本枚举再写入证据。"""

    EMAIL = "email"


class MessagePurpose(StrEnum):
    """消息目的。

    OD-10 已把线索跟进归类为 marketing / outreach。首期只有 ``marketing``
    能进入发送路径；``transactional`` 保留在模型中，但策略引擎会拒绝它，
    直到 Owner 另行批准事务性消息的规则。
    """

    MARKETING = "marketing"
    TRANSACTIONAL = "transactional"


class EvidenceStatus(StrEnum):
    """一条许可证据的状态。``unknown`` 永远不等于许可。"""

    GRANTED = "granted"
    REVOKED = "revoked"
    UNKNOWN = "unknown"


class EvidenceSource(StrEnum):
    """证据来自哪里，用于审计和人工复核。"""

    USER = "user"
    IMPORT = "import"
    PROVIDER = "provider"
    SYSTEM = "system"


class WebhookEventType(StrEnum):
    """归一化后的供应商投递事件类型（CF-108）。

    供应商原始载荷必须先映射到这四种之一；未知类型一律拒绝，不能作为
    静默忽略的未知事件入库。
    """

    DELIVERY = "delivery"
    BOUNCE = "bounce"
    COMPLAINT = "complaint"
    UNSUBSCRIBE = "unsubscribe"


class WebhookDeliveryState(StrEnum):
    """provider-neutral 投递状态，与 CF-063 的 ``DeliveryState`` 保持一致。"""

    ACCEPTED = "accepted"
    DELIVERED = "delivered"
    DEFERRED = "deferred"
    BOUNCED = "bounced"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""

    return [member.value for member in enum_type]


class CommunicationPolicyVersion(Base):
    """一个不可改写的策略版本快照。"""

    __tablename__ = "communication_policy_version"
    __table_args__ = (
        # 业务唯一键，同时是规则表复合外键的目标。
        UniqueConstraint(
            "tenant_id",
            "policy_version",
            name="uq_communication_policy_version_tenant_version",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_policy_version_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "created_by_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_communication_policy_version_created_by",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "length(btrim(policy_version)) > 0",
            name="policy_version_present",
        ),
        CheckConstraint(
            "rules_hash ~ '^[0-9a-f]{64}$'",
            name="rules_hash_format",
        ),
        CheckConstraint(
            "length(btrim(description)) > 0",
            name="description_present",
        ),
        # 按租户读取「当前生效的策略版本」时用这条索引。
        Index(
            "ix_communication_policy_version_active",
            "tenant_id",
            "effective_from",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    rules_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_membership_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CommunicationJurisdictionRule(Base):
    """一个策略版本内的单条司法管辖区规则。"""

    __tablename__ = "communication_jurisdiction_rule"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "policy_version",
            "jurisdiction",
            "channel",
            "message_purpose",
            name="uq_communication_jurisdiction_rule_scope",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_jurisdiction_rule_tenant",
            ondelete="CASCADE",
        ),
        # 规则只能属于本租户、本版本的策略；策略版本本身不可改写。
        ForeignKeyConstraint(
            ["tenant_id", "policy_version"],
            [
                "communication_policy_version.tenant_id",
                "communication_policy_version.policy_version",
            ],
            name="fk_communication_jurisdiction_rule_policy_version",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "channel IN ('email')",
            name="channel_valid",
        ),
        CheckConstraint(
            "message_purpose IN ('marketing', 'transactional')",
            name="purpose_valid",
        ),
        CheckConstraint(
            "length(btrim(jurisdiction)) > 0",
            name="jurisdiction_present",
        ),
        CheckConstraint(
            "length(btrim(timezone_name)) > 0",
            name="timezone_name_present",
        ),
        CheckConstraint(
            "local_utc_offset_minutes BETWEEN -720 AND 840",
            name="offset_range",
        ),
        CheckConstraint(
            "(allowed_start_local_time IS NULL) = (allowed_end_local_time IS NULL)",
            name="window_pair",
        ),
        CheckConstraint(
            "frequency_limit_per_window >= 0",
            name="frequency_limit_non_negative",
        ),
        CheckConstraint(
            "frequency_window_hours > 0",
            name="frequency_window_positive",
        ),
        CheckConstraint(
            "length(btrim(basis_note)) > 0",
            name="basis_present",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(32), nullable=False)
    channel: Mapped[CommunicationChannel] = mapped_column(
        Enum(
            CommunicationChannel,
            native_enum=False,
            length=16,
            name="communication_channel",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    message_purpose: Mapped[MessagePurpose] = mapped_column(
        Enum(
            MessagePurpose,
            native_enum=False,
            length=16,
            name="communication_message_purpose",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    allowed_start_local_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    allowed_end_local_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False)
    local_utc_offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    frequency_limit_per_window: Mapped[int] = mapped_column(Integer, nullable=False)
    frequency_window_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    basis_note: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CommunicationPermissionEvidence(Base):
    """一条追加式的通信许可证据。"""

    __tablename__ = "communication_permission_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_permission_evidence_tenant",
            ondelete="CASCADE",
        ),
        Index(
            "ix_communication_permission_evidence_lookup",
            "tenant_id",
            "recipient_identifier",
            "channel",
            "message_purpose",
            "captured_at",
        ),
        CheckConstraint(
            "channel IN ('email')",
            name="channel_valid",
        ),
        CheckConstraint(
            "message_purpose IN ('marketing', 'transactional')",
            name="purpose_valid",
        ),
        CheckConstraint(
            "status IN ('granted', 'revoked', 'unknown')",
            name="status_valid",
        ),
        CheckConstraint(
            "source IN ('user', 'import', 'provider', 'system')",
            name="source_valid",
        ),
        CheckConstraint(
            "length(btrim(recipient_identifier)) > 0",
            name="recipient_present",
        ),
        CheckConstraint(
            "length(btrim(evidence_ref)) > 0",
            name="evidence_ref_present",
        ),
        CheckConstraint(
            "length(btrim(policy_version)) > 0",
            name="policy_version_present",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # 规范化后的收件人标识（例如小写邮箱）。它用于按证据检索，但绝不能
    # 出现在日志、错误信息或 API 响应中。
    recipient_identifier: Mapped[str] = mapped_column(String(320), nullable=False)
    channel: Mapped[CommunicationChannel] = mapped_column(
        Enum(
            CommunicationChannel,
            native_enum=False,
            length=16,
            name="communication_channel",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    message_purpose: Mapped[MessagePurpose] = mapped_column(
        Enum(
            MessagePurpose,
            native_enum=False,
            length=16,
            name="communication_message_purpose",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    status: Mapped[EvidenceStatus] = mapped_column(
        Enum(
            EvidenceStatus,
            native_enum=False,
            length=16,
            name="communication_evidence_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    source: Mapped[EvidenceSource] = mapped_column(
        Enum(
            EvidenceSource,
            native_enum=False,
            length=16,
            name="communication_evidence_source",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 指向外部证据系统的不透明引用；不得包含证据原文或敏感内容。
    evidence_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SuppressionReason(StrEnum):
    """Why a recipient must not be contacted on a channel (CF-061).

    Every value is a hard stop for automated sending. Withdrawing a
    suppression is deliberately not modelled here: history is append-only, so
    a future release reason would have to be a new record, never an update.
    """

    UNSUBSCRIBED = "unsubscribed"
    COMPLAINED = "complained"
    HARD_BOUNCED = "hard_bounced"
    MANUAL = "manual"


class CommunicationSuppression(Base):
    """One append-only suppression record (CF-061).

    There is intentionally **no** foreign key to ``lead`` or ``contact``.
    Suppression must outlive the lead that triggered it: deleting a lead (or
    the whole contact) must not silently re-enable sending. The recipient is
    identified by the normalized ``recipient_identifier`` value alone.

    Multiple records for the same recipient and channel are expected: a
    recipient can unsubscribe, complain and hard-bounce over time. Readers
    take the newest row by ``(captured_at, id)``; all rows are kept.
    """

    __tablename__ = "communication_suppression"
    __table_args__ = (
        # One exact event once; repeats with a different time/reason/source
        # are separate history rows.
        UniqueConstraint(
            "tenant_id",
            "recipient_identifier",
            "channel",
            "captured_at",
            "reason",
            "evidence_ref",
            name="uq_communication_suppression_event",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_suppression_tenant",
            ondelete="CASCADE",
        ),
        Index(
            "ix_communication_suppression_lookup",
            "tenant_id",
            "recipient_identifier",
            "channel",
            "captured_at",
        ),
        CheckConstraint(
            "channel IN ('email')",
            name="channel_valid",
        ),
        CheckConstraint(
            "reason IN ('unsubscribed', 'complained', 'hard_bounced', 'manual')",
            name="reason_valid",
        ),
        CheckConstraint(
            "source IN ('user', 'import', 'provider', 'system')",
            name="source_valid",
        ),
        CheckConstraint(
            "length(btrim(recipient_identifier)) > 0",
            name="recipient_present",
        ),
        CheckConstraint(
            "length(btrim(evidence_ref)) > 0",
            name="evidence_ref_present",
        ),
        CheckConstraint(
            "length(btrim(policy_version)) > 0",
            name="policy_version_present",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # 规范化后的收件人标识（邮箱小写、去空白）。绝不能出现在日志或错误信息中。
    recipient_identifier: Mapped[str] = mapped_column(String(320), nullable=False)
    channel: Mapped[CommunicationChannel] = mapped_column(
        Enum(
            CommunicationChannel,
            native_enum=False,
            length=16,
            name="communication_channel",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    reason: Mapped[SuppressionReason] = mapped_column(
        Enum(
            SuppressionReason,
            native_enum=False,
            length=16,
            name="communication_suppression_reason",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    source: Mapped[EvidenceSource] = mapped_column(
        Enum(
            EvidenceSource,
            native_enum=False,
            length=16,
            name="communication_evidence_source",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 指向外部系统（供应商 webhook、导入批次、人工工单）的不透明引用。
    evidence_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    #: OD-29: set when a data subject erasure replaced ``recipient_identifier``
    #: with its salted hash. The row is retained under Art. 17(3)(b) so the
    #: recipient stays suppressed; no plaintext address remains.
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CommunicationUnsubscribeToken(Base):
    """A single-use, opaque unsubscribe token (CF-061).

    Only the SHA-256 hash of the token is stored. The plaintext is returned
    once by :func:`backend.communication.suppression_service.issue_unsubscribe_token`
    and is never persisted, so a database leak cannot reconstruct a usable
    link. ``consumed_at`` is the only mutable column on this table; it is set
    exactly once to prevent replay.
    """

    __tablename__ = "communication_unsubscribe_token"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "token_hash",
            name="uq_communication_unsubscribe_token_hash",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_unsubscribe_token_tenant",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "token_hash ~ '^[0-9a-f]{64}$'",
            name="token_hash_format",
        ),
        CheckConstraint(
            "channel IN ('email')",
            name="channel_valid",
        ),
        CheckConstraint(
            "length(btrim(recipient_identifier)) > 0",
            name="recipient_present",
        ),
        CheckConstraint(
            "expires_at > issued_at",
            name="expiry_after_issue",
        ),
        CheckConstraint(
            "consumed_at IS NULL OR consumed_at >= issued_at",
            name="consumed_after_issue",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_identifier: Mapped[str] = mapped_column(String(320), nullable=False)
    channel: Mapped[CommunicationChannel] = mapped_column(
        Enum(
            CommunicationChannel,
            native_enum=False,
            length=16,
            name="communication_channel",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CommunicationWebhookEvent(Base):
    """One received provider webhook event (CF-108).

    Rows are tenant-scoped through the provider configuration resolved on the
    server, never through a value supplied by the payload. The raw payload is
    not stored: ``payload_digest`` is its SHA-256 digest and
    ``idempotency_fingerprint`` is a digest of the normalized event content
    (provider, type, delivery state, recipient). The recipient itself is only
    written to the suppression history, never to this table.

    Uniqueness is twofold: one row per provider event id and one row per
    content fingerprint. A repeat delivery with the same fingerprint is a
    duplicate (``200``); the same event id with a different fingerprint is a
    conflict (``409``).
    """

    __tablename__ = "communication_webhook_event"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "provider",
            "provider_event_id",
            name="uq_communication_webhook_event_provider_event",
        ),
        UniqueConstraint(
            "tenant_id",
            "provider",
            "idempotency_fingerprint",
            name="uq_communication_webhook_event_fingerprint",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_webhook_event_tenant",
            ondelete="CASCADE",
        ),
        Index(
            "ix_communication_webhook_event_received",
            "tenant_id",
            "received_at",
        ),
        CheckConstraint(provider_check_sql(), name="provider_valid"),
        CheckConstraint(
            "event_type IN ('delivery', 'bounce', 'complaint', 'unsubscribe')",
            name="event_type_valid",
        ),
        CheckConstraint(
            "delivery_state IN"
            " ('accepted', 'delivered', 'deferred', 'bounced', 'rejected', 'unknown')",
            name="delivery_state_valid",
        ),
        CheckConstraint(
            "length(btrim(provider_event_id)) > 0",
            name="provider_event_id_present",
        ),
        CheckConstraint(
            "idempotency_fingerprint ~ '^[0-9a-f]{64}$'",
            name="fingerprint_format",
        ),
        CheckConstraint(
            "payload_digest ~ '^[0-9a-f]{64}$'",
            name="payload_digest_format",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[WebhookEventType] = mapped_column(
        Enum(
            WebhookEventType,
            native_enum=False,
            length=16,
            name="communication_webhook_event_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    delivery_state: Mapped[WebhookDeliveryState] = mapped_column(
        Enum(
            WebhookDeliveryState,
            native_enum=False,
            length=16,
            name="communication_webhook_delivery_state",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    idempotency_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


APPEND_ONLY_TABLES: tuple[str, ...] = (
    "communication_permission_evidence",
    "communication_policy_version",
    "communication_jurisdiction_rule",
    "communication_suppression",
)

# 数据库级不可改写保证。测试通过 ``Base.metadata.create_all`` 建表，因此还需要
# 在测试 schema 中执行同一段 SQL；迁移文件里保存一份等价快照，避免未来模型
# 变更破坏历史迁移。
APPEND_ONLY_TRIGGER_SQL: tuple[str, ...] = (
    """
    CREATE OR REPLACE FUNCTION communication_reject_mutation()
    RETURNS trigger
    LANGUAGE plpgsql
    AS $$
    BEGIN
        RAISE EXCEPTION
            'communication history is append-only: % on % is not permitted',
            TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END;
    $$;
    """,
    """
    CREATE TRIGGER communication_permission_evidence_append_only
    BEFORE UPDATE OR DELETE ON communication_permission_evidence
    FOR EACH ROW EXECUTE FUNCTION communication_reject_mutation();
    """,
    """
    CREATE TRIGGER communication_policy_version_append_only
    BEFORE UPDATE OR DELETE ON communication_policy_version
    FOR EACH ROW EXECUTE FUNCTION communication_reject_mutation();
    """,
    """
    CREATE TRIGGER communication_jurisdiction_rule_append_only
    BEFORE UPDATE OR DELETE ON communication_jurisdiction_rule
    FOR EACH ROW EXECUTE FUNCTION communication_reject_mutation();
    """,
    # OD-29 (CF-185): a suppression row may be rewritten exactly once, from a
    # plaintext address to its salted hash. Every other UPDATE and every
    # DELETE is still rejected, so the history stays append-only.
    """
    CREATE OR REPLACE FUNCTION communication_suppression_allow_erased_rewrite()
    RETURNS trigger
    LANGUAGE plpgsql
    AS $$
    BEGIN
        IF TG_OP = 'UPDATE'
            AND OLD.erased_at IS NULL
            AND NEW.erased_at IS NOT NULL
            AND OLD.recipient_identifier NOT LIKE 'hmac-sha256:%'
            AND NEW.recipient_identifier LIKE 'hmac-sha256:%'
            AND NEW.id = OLD.id
            AND NEW.tenant_id = OLD.tenant_id
            AND NEW.channel = OLD.channel
            AND NEW.reason = OLD.reason
            AND NEW.source = OLD.source
            AND NEW.captured_at = OLD.captured_at
            AND NEW.policy_version = OLD.policy_version
            AND NEW.created_at = OLD.created_at
        THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION
            'communication history is append-only: % on % is not permitted',
            TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END;
    $$;
    """,
    """
    CREATE TRIGGER communication_suppression_append_only
    BEFORE UPDATE OR DELETE ON communication_suppression
    FOR EACH ROW EXECUTE FUNCTION communication_suppression_allow_erased_rewrite();
    """,
)
