"""纯函数通信策略引擎（CF-060）。

判定「现在是否允许自动发送」只依赖显式输入，不访问数据库、不调用模型、
不读取系统时钟：

* 收件人上下文（司法管辖区、收件人类型）；
* 消息目的与渠道；
* 当前时间（由调用方注入，生产默认走 ``due_reference``）；
* 该收件人的许可证据集合；
* 当前策略版本及其司法管辖区规则；
* 策略窗口内已发送条数。

核心不变量：**未知即阻止**。管辖区未知、收件人类型未知、证据缺失或状态为
``unknown``、缺少匹配的司法管辖区规则，全部返回 ``blocked`` 并给出原因码。
模块中没有任何「默认放行」的分支。

判定是确定性的：同一输入永远得到同一结果。证据按 ``(captured_at,
evidence_ref)`` 取最新一条；规则按 ``rule_id`` 排序取第一条，避免依赖输入
顺序。策略层还会拒绝同一作用域下重复的规则。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.communication.models import (
    CommunicationChannel,
    EvidenceStatus,
    MessagePurpose,
)


class RecipientType(StrEnum):
    """判定所需的收件人类型。``unknown`` 永远阻止发送。"""

    CONSUMER = "consumer"
    BUSINESS = "business"
    UNKNOWN = "unknown"


class ReasonCode(StrEnum):
    """结构化阻止原因。每个代码都必须能独立解释一次拒绝。"""

    PURPOSE_NOT_IN_SEND_PATH = "purpose_not_in_send_path"
    CHANNEL_NOT_SUPPORTED = "channel_not_supported"
    POLICY_NOT_EFFECTIVE = "policy_not_effective"
    JURISDICTION_UNKNOWN = "jurisdiction_unknown"
    RECIPIENT_TYPE_UNKNOWN = "recipient_type_unknown"
    EVIDENCE_MISSING = "evidence_missing"
    EVIDENCE_UNKNOWN = "evidence_unknown"
    EVIDENCE_REVOKED = "evidence_revoked"
    JURISDICTION_RULE_MISSING = "jurisdiction_rule_missing"
    JURISDICTION_NOT_ALLOWED = "jurisdiction_not_allowed"
    OUTSIDE_ALLOWED_WINDOW = "outside_allowed_window"
    FREQUENCY_LIMIT_EXCEEDED = "frequency_limit_exceeded"
    # CF-064 send gate. Appended only: the codes above keep their meaning and
    # ``evaluate_send_permission`` never returns the codes below.
    IDEMPOTENCY_KEY_MISSING = "idempotency_key_missing"
    SENDER_IDENTITY_MISSING = "sender_identity_missing"
    SENDER_IDENTITY_UNVERIFIED = "sender_identity_unverified"
    WORKFLOW_CONTEXT_MISSING = "workflow_context_missing"
    WORKFLOW_RUN_MISSING = "workflow_run_missing"
    WORKFLOW_STEP_MISSING = "workflow_step_missing"
    WORKFLOW_RUN_STOPPED = "workflow_run_stopped"
    WORKFLOW_STEP_STOPPED = "workflow_step_stopped"
    RECIPIENT_SUPPRESSED = "recipient_suppressed"
    SUPPRESSION_CHECK_UNAVAILABLE = "suppression_check_unavailable"
    FREQUENCY_INPUT_MISSING = "frequency_input_missing"
    GATE_INPUT_MISSING = "gate_input_missing"
    # CF-113 emergency outbound pause. Appended only; the workspace control is
    # a separate switch from workflow/automation pause.
    OUTBOUND_EMERGENCY_PAUSED = "outbound_emergency_paused"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value


class RecipientContext(_FrozenModel):
    """判定时的收件人上下文。

    ``jurisdiction`` 是 ISO 3166-1 alpha-2 国家码（如 ``DE``）或地区码
    （如 ``EU``）。空字符串与 ``None`` 都表示未知，会阻止发送。
    """

    jurisdiction: str | None = None
    recipient_type: RecipientType = RecipientType.UNKNOWN

    @field_validator("jurisdiction", mode="before")
    @classmethod
    def _normalize_jurisdiction(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise TypeError("jurisdiction must be a string or None")
        normalized = value.strip().upper()
        return normalized or None


class EvidenceSnapshot(_FrozenModel):
    """一条参与判定的许可证据。不含任何证据原文。"""

    status: EvidenceStatus
    channel: CommunicationChannel
    message_purpose: MessagePurpose
    captured_at: datetime
    evidence_ref: str = Field(min_length=1, max_length=200)
    policy_version: str = Field(min_length=1, max_length=64)

    @field_validator("captured_at")
    @classmethod
    def _aware_capture(cls, value: datetime) -> datetime:
        return _require_aware(value)


class PolicyVersionRef(_FrozenModel):
    """当前生效的策略版本引用。"""

    policy_version: str = Field(min_length=1, max_length=64)
    rules_hash: str = Field(min_length=64, max_length=64)
    effective_from: datetime | None = None

    @field_validator("effective_from")
    @classmethod
    def _aware_effective_from(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _require_aware(value)


class JurisdictionRule(_FrozenModel):
    """一个策略版本内的司法管辖区规则。

    ``allowed_start_local_time`` 与 ``allowed_end_local_time`` 必须同时存在或
    同时为空；为空表示不限制时段。若两者相等（例如 00:00 到 00:00），按
    全天允许处理；否则区间是半开的 ``[start, end)``，``start > end`` 表示
    跨越午夜的窗口。

    本地时间由 ``timezone_name``（审计说明，例如 ``Europe/Berlin``）与
    ``local_utc_offset_minutes``（实际判定用的固定偏移）共同定义。首期不引入
    tzdata 依赖，因此 DST 变化必须通过新的策略版本显式更新偏移；这比静默地
    依赖运行环境时区更可审计。
    """

    rule_id: str = Field(min_length=1, max_length=64)
    jurisdiction: str = Field(min_length=1, max_length=32)
    channel: CommunicationChannel
    message_purpose: MessagePurpose
    allowed: bool
    allowed_start_local_time: time | None = None
    allowed_end_local_time: time | None = None
    timezone_name: str = Field(min_length=1, max_length=64)
    local_utc_offset_minutes: int = Field(ge=-720, le=840)
    frequency_limit_per_window: int = Field(ge=0)
    frequency_window_hours: int = Field(ge=1)
    basis_note: str = Field(min_length=1, max_length=500)

    @field_validator("jurisdiction")
    @classmethod
    def _normalize_rule_jurisdiction(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("jurisdiction must not be blank")
        return normalized

    @field_validator("allowed_start_local_time", "allowed_end_local_time")
    @classmethod
    def _naive_local_time(cls, value: time | None) -> time | None:
        if value is not None and value.tzinfo is not None:
            raise ValueError("allowed window times must be local wall-clock times")
        return value

    @field_validator("timezone_name")
    @classmethod
    def _timezone_name_present(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("timezone_name must not be blank")
        return normalized

    @model_validator(mode="after")
    def _window_pair(self) -> JurisdictionRule:
        has_start = self.allowed_start_local_time is not None
        has_end = self.allowed_end_local_time is not None
        if has_start != has_end:
            raise ValueError("allowed window start and end must both be set or both be None")
        return self


class SendPermissionRequest(_FrozenModel):
    """一次判定所需的全部输入。"""

    purpose: MessagePurpose
    channel: CommunicationChannel
    recipient: RecipientContext
    now: datetime
    evidence: tuple[EvidenceSnapshot, ...] = ()
    policy_version: PolicyVersionRef
    jurisdiction_rules: tuple[JurisdictionRule, ...] = ()
    sent_count_in_window: int = Field(default=0, ge=0)

    @field_validator("now")
    @classmethod
    def _aware_now(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @model_validator(mode="after")
    def _unique_rule_scope(self) -> SendPermissionRequest:
        scopes: set[tuple[str, CommunicationChannel, MessagePurpose]] = set()
        rule_ids: set[str] = set()
        for rule in self.jurisdiction_rules:
            if rule.rule_id in rule_ids:
                raise ValueError(f"duplicate rule_id: {rule.rule_id}")
            rule_ids.add(rule.rule_id)
            scope = (rule.jurisdiction, rule.channel, rule.message_purpose)
            if scope in scopes:
                raise ValueError(
                    "duplicate jurisdiction/channel/purpose rule scope; "
                    "conflicts must be resolved before evaluation"
                )
            scopes.add(scope)
        return self


class SendPermissionDecision(_FrozenModel):
    """判定结果。``allowed`` 为真时 ``reasons`` 为空。"""

    allowed: bool
    reasons: tuple[ReasonCode, ...]
    policy_version: str
    matched_rule_id: str | None


def _latest_evidence(
    evidence: tuple[EvidenceSnapshot, ...],
    *,
    channel: CommunicationChannel,
    purpose: MessagePurpose,
) -> EvidenceSnapshot | None:
    relevant = [
        item for item in evidence if item.channel is channel and item.message_purpose is purpose
    ]
    if not relevant:
        return None
    # 确定性：同一时刻的两条证据按 evidence_ref 排序，不依赖输入顺序。
    return max(relevant, key=lambda item: (item.captured_at, item.evidence_ref))


def _within_allowed_window(rule: JurisdictionRule, now: datetime) -> bool:
    start = rule.allowed_start_local_time
    end = rule.allowed_end_local_time
    if start is None or end is None:
        return True
    if start == end:
        # 明确约定：起止相同表示全天允许。
        return True
    local_zone = dt_timezone(timedelta(minutes=rule.local_utc_offset_minutes))
    local_time = now.astimezone(local_zone).timetz().replace(tzinfo=None)
    if start < end:
        return start <= local_time < end
    # 跨越午夜的窗口，例如 20:00–06:00。
    return local_time >= start or local_time < end


def evaluate_send_permission(request: SendPermissionRequest) -> SendPermissionDecision:
    """判定是否允许在 ``request.now`` 自动发送。

    返回结构化原因码列表；只要列表非空，``allowed`` 必定为 ``False``。
    """

    reasons: list[ReasonCode] = []

    if request.purpose is not MessagePurpose.MARKETING:
        # 首期只有营销/外联消息进入发送路径；事务性消息需另行批准。
        reasons.append(ReasonCode.PURPOSE_NOT_IN_SEND_PATH)
    if request.channel is not CommunicationChannel.EMAIL:
        reasons.append(ReasonCode.CHANNEL_NOT_SUPPORTED)

    effective_from = request.policy_version.effective_from
    if effective_from is not None and request.now < effective_from:
        reasons.append(ReasonCode.POLICY_NOT_EFFECTIVE)

    jurisdiction = request.recipient.jurisdiction
    if jurisdiction is None:
        reasons.append(ReasonCode.JURISDICTION_UNKNOWN)
    if request.recipient.recipient_type is RecipientType.UNKNOWN:
        reasons.append(ReasonCode.RECIPIENT_TYPE_UNKNOWN)

    latest = _latest_evidence(
        request.evidence,
        channel=request.channel,
        purpose=request.purpose,
    )
    if latest is None:
        reasons.append(ReasonCode.EVIDENCE_MISSING)
    elif latest.status is EvidenceStatus.UNKNOWN:
        reasons.append(ReasonCode.EVIDENCE_UNKNOWN)
    elif latest.status is EvidenceStatus.REVOKED:
        reasons.append(ReasonCode.EVIDENCE_REVOKED)

    matched_rule: JurisdictionRule | None = None
    if jurisdiction is not None:
        candidates = [
            rule
            for rule in request.jurisdiction_rules
            if rule.jurisdiction == jurisdiction
            and rule.channel is request.channel
            and rule.message_purpose is request.purpose
        ]
        if not candidates:
            reasons.append(ReasonCode.JURISDICTION_RULE_MISSING)
        else:
            matched_rule = min(candidates, key=lambda rule: rule.rule_id)
            if not matched_rule.allowed:
                reasons.append(ReasonCode.JURISDICTION_NOT_ALLOWED)
            else:
                if not _within_allowed_window(matched_rule, request.now):
                    reasons.append(ReasonCode.OUTSIDE_ALLOWED_WINDOW)
                if request.sent_count_in_window >= matched_rule.frequency_limit_per_window:
                    reasons.append(ReasonCode.FREQUENCY_LIMIT_EXCEEDED)

    return SendPermissionDecision(
        allowed=not reasons,
        reasons=tuple(reasons),
        policy_version=request.policy_version.policy_version,
        matched_rule_id=None if matched_rule is None else matched_rule.rule_id,
    )


def canonical_rules_hash(rules: tuple[JurisdictionRule, ...]) -> str:
    """计算规则集合的规范化 SHA-256。

    规则先按 ``rule_id`` 排序，再以排序键、紧凑分隔符序列化，所以声明顺序
    和空白不会改变哈希。策略版本一旦写入就保存这个哈希，任何规则改动都必须
    产生新版本。
    """

    canonical = [
        rule.model_dump(mode="json") for rule in sorted(rules, key=lambda item: item.rule_id)
    ]
    payload = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
