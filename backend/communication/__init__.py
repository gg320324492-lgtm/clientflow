"""通信策略与许可证据（CF-060）。

本包只负责三件事：

* 存储「某位收件人在某个渠道、某种消息目的下是否被许可」的追加式证据；
* 存储不可改写的策略版本及其司法管辖区规则；
* 提供纯函数 ``evaluate_send_permission`` 判断「现在是否允许发送」。

它不发送邮件（CF-063）、不实现抑制名单（CF-061），也不做发送时门禁
（CF-064）。那些卡在本包之上组合使用，不得绕过本包的判定结果。
"""

from backend.communication.models import (
    APPEND_ONLY_TABLES,
    APPEND_ONLY_TRIGGER_SQL,
    CommunicationChannel,
    CommunicationJurisdictionRule,
    CommunicationPermissionEvidence,
    CommunicationPolicyVersion,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
)
from backend.communication.policy import (
    EvidenceSnapshot,
    JurisdictionRule,
    PolicyVersionRef,
    ReasonCode,
    RecipientContext,
    RecipientType,
    SendPermissionDecision,
    SendPermissionRequest,
    canonical_rules_hash,
    evaluate_send_permission,
)
from backend.communication.service import (
    PolicyVersionConflictError,
    append_permission_evidence,
    append_policy_version,
    find_permission_evidence_conflict,
    load_active_policy_version,
    load_jurisdiction_rules,
    load_permission_evidence,
)

__all__ = [
    "APPEND_ONLY_TABLES",
    "APPEND_ONLY_TRIGGER_SQL",
    "CommunicationChannel",
    "CommunicationJurisdictionRule",
    "CommunicationPermissionEvidence",
    "CommunicationPolicyVersion",
    "EvidenceSnapshot",
    "EvidenceSource",
    "EvidenceStatus",
    "JurisdictionRule",
    "MessagePurpose",
    "PolicyVersionConflictError",
    "PolicyVersionRef",
    "ReasonCode",
    "RecipientContext",
    "RecipientType",
    "SendPermissionDecision",
    "SendPermissionRequest",
    "append_permission_evidence",
    "append_policy_version",
    "canonical_rules_hash",
    "evaluate_send_permission",
    "find_permission_evidence_conflict",
    "load_active_policy_version",
    "load_jurisdiction_rules",
    "load_permission_evidence",
]
