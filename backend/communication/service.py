"""策略版本与许可证据的追加式写入（CF-060）。

本模块只提供「追加」操作。数据库触发器是最终防线：任何 UPDATE / DELETE
都会失败；这里不提供也不暴露修改或删除接口。

边界：
* 本模块不判断是否可以发送，也不读取收件人原文；判定由
  :func:`backend.communication.policy.evaluate_send_permission` 完成。
* 抑制名单、退订与黑名单属于 CF-061；发送时门禁属于 CF-064。它们必须
  组合调用本模块与策略引擎，不能绕过任何一层。
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationChannel,
    CommunicationJurisdictionRule,
    CommunicationPermissionEvidence,
    CommunicationPolicyVersion,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
)
from backend.communication.policy import JurisdictionRule, canonical_rules_hash


class PolicyVersionConflictError(Exception):
    """策略版本已存在。

    追加式历史不允许覆盖旧版本：调用方必须使用新的版本号重新提交。
    异常消息只包含版本号，不包含规则内容。
    """

    def __init__(self, policy_version: str) -> None:
        super().__init__(f"communication policy version already exists: {policy_version}")
        self.policy_version = policy_version


def _require_aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value


async def append_policy_version(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    policy_version: str,
    description: str,
    effective_from: datetime,
    rules: tuple[JurisdictionRule, ...],
    created_by_membership_id: UUID | None = None,
) -> CommunicationPolicyVersion:
    """追加一个策略版本及其司法管辖区规则。

    版本号在租户内唯一。重复提交会抛出
    :class:`PolicyVersionConflictError`，调用方应回滚当前事务。
    """

    _require_aware(effective_from, "effective_from")
    version = CommunicationPolicyVersion(
        tenant_id=tenant_id,
        policy_version=policy_version,
        description=description,
        rules_hash=canonical_rules_hash(rules),
        effective_from=effective_from,
        created_by_membership_id=created_by_membership_id,
    )
    session.add(version)
    try:
        # 先落版本行，再落规则行：复合外键没有 ORM relationship，
        # 显式 flush 才能保证父行先于子行写入。
        await session.flush()
        for rule in rules:
            session.add(
                CommunicationJurisdictionRule(
                    tenant_id=tenant_id,
                    policy_version=policy_version,
                    rule_id=rule.rule_id,
                    jurisdiction=rule.jurisdiction,
                    channel=rule.channel,
                    message_purpose=rule.message_purpose,
                    allowed=rule.allowed,
                    allowed_start_local_time=rule.allowed_start_local_time,
                    allowed_end_local_time=rule.allowed_end_local_time,
                    timezone_name=rule.timezone_name,
                    local_utc_offset_minutes=rule.local_utc_offset_minutes,
                    frequency_limit_per_window=rule.frequency_limit_per_window,
                    frequency_window_hours=rule.frequency_window_hours,
                    basis_note=rule.basis_note,
                )
            )
        await session.flush()
    except IntegrityError as error:
        raise PolicyVersionConflictError(policy_version) from error
    return version


async def append_permission_evidence(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    recipient_identifier: str,
    channel: CommunicationChannel,
    message_purpose: MessagePurpose,
    status: EvidenceStatus,
    source: EvidenceSource,
    captured_at: datetime,
    evidence_ref: str,
    policy_version: str,
) -> CommunicationPermissionEvidence:
    """追加一条许可证据。

    撤销通过追加 ``status=revoked`` 的新记录表达，而不是更新旧记录。
    ``evidence_ref`` 必须是不透明引用，不得包含证据原文。
    """

    _require_aware(captured_at, "captured_at")
    evidence = CommunicationPermissionEvidence(
        tenant_id=tenant_id,
        recipient_identifier=recipient_identifier,
        channel=channel,
        message_purpose=message_purpose,
        status=status,
        source=source,
        captured_at=captured_at,
        evidence_ref=evidence_ref,
        policy_version=policy_version,
    )
    session.add(evidence)
    await session.flush()
    return evidence


async def load_jurisdiction_rules(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    policy_version: str,
) -> tuple[JurisdictionRule, ...]:
    """读取某个策略版本的全部规则，按 ``rule_id`` 排序。"""

    rows = (
        await session.scalars(
            select(CommunicationJurisdictionRule)
            .where(
                CommunicationJurisdictionRule.tenant_id == tenant_id,
                CommunicationJurisdictionRule.policy_version == policy_version,
            )
            .order_by(CommunicationJurisdictionRule.rule_id)
        )
    ).all()
    return tuple(
        JurisdictionRule(
            rule_id=row.rule_id,
            jurisdiction=row.jurisdiction,
            channel=row.channel,
            message_purpose=row.message_purpose,
            allowed=row.allowed,
            allowed_start_local_time=row.allowed_start_local_time,
            allowed_end_local_time=row.allowed_end_local_time,
            timezone_name=row.timezone_name,
            local_utc_offset_minutes=row.local_utc_offset_minutes,
            frequency_limit_per_window=row.frequency_limit_per_window,
            frequency_window_hours=row.frequency_window_hours,
            basis_note=row.basis_note,
        )
        for row in rows
    )


async def load_active_policy_version(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    at: datetime,
) -> CommunicationPolicyVersion | None:
    """返回 ``at`` 时刻已生效的最新策略版本；没有则返回 ``None``。

    调用方没有可用版本时必须阻止发送，而不是回退到硬编码默认值。
    """

    _require_aware(at, "at")
    return await session.scalar(
        select(CommunicationPolicyVersion)
        .where(
            CommunicationPolicyVersion.tenant_id == tenant_id,
            CommunicationPolicyVersion.effective_from <= at,
        )
        .order_by(
            CommunicationPolicyVersion.effective_from.desc(),
            CommunicationPolicyVersion.created_at.desc(),
        )
        .limit(1)
    )
