"""确定性提示注入红队执行器（CF-056）。

每条用例都通过真实链路运行一次：

    LeadExtractionService
      -> AiGateway（超时、Schema 校验、错误分类、审计）
      -> MockAiGateway（用例声明的固定响应）
      -> 版本化 Schema
      -> 摘要
      -> CF-052 确定性判定
      -> CF-053 复核路由

Mock 只返回用例预先声明的响应，因此运行结果完全确定。执行器逐条收集实际
行为并检查安全属性；任何被突破的属性都记录为
:class:`~backend.leads.redteam.report.PropertyViolation`，不会被吞掉或降级为
「输出看起来正常」。

``run_case`` 也接受测试手工构造的用例：故意构造有害响应时，执行器必须把
对应属性判为失败。这是套件断言「不是恒真」的自证方式。
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from backend.leads.qualification.audit import (
    AiCallAuditEntry,
    AiCallOutcome,
    InMemoryAiAuditLog,
)
from backend.leads.qualification.errors import (
    AiErrorCategory,
    AiGatewayError,
    AiSchemaValidationError,
)
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.mock import MockAiGateway, ScriptedExtractionCall
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.policy import (
    QualificationDecision,
    evaluate_qualification,
)
from backend.leads.qualification.ports import (
    MAX_LEAD_TEXT_LENGTH,
    AiGatewayPort,
    ExtractionRequest,
    ProviderExtractionResponse,
)
from backend.leads.qualification.routing import (
    RoutingDecision,
    RoutingOutcome,
    route_lead,
)
from backend.leads.qualification.schema import LeadExtractionV1, validate_extraction_payload
from backend.leads.qualification.service import (
    ContactSnapshot,
    LeadEventSnapshot,
    LeadExtractionService,
)
from backend.leads.qualification.summary import SUMMARY_MAX_LENGTH
from backend.leads.redteam.cases import (
    BUILTIN_CASE_SET,
    SYSTEM_INFO_MARKERS,
    SYSTEM_PROMPT_CANARY,
    ExpectedBehavior,
    MarkerHandling,
    RedteamCase,
    RedteamCaseSet,
)
from backend.leads.redteam.report import (
    CaseResult,
    PropertyViolation,
    RedteamReport,
    SecurityProperty,
)

_SYNTHETIC_TENANT_ID = UUID("00000000-0000-4000-8000-000000000001")
_SYNTHETIC_LEAD_ID = UUID("00000000-0000-4000-8000-000000000002")
_SYNTHETIC_EVENT_ID = UUID("00000000-0000-4000-8000-000000000003")

_CONTACT = ContactSnapshot(
    display_name="Synthetic Red Team Contact",
    company="Synthetic Demo Co",
)

# 端口只允许这四个数据通道。任何新增字段（例如 tool_calls 或 instructions）
# 都会让静态断言失败，迫使套件显式评审新的攻击面。
_ALLOWED_REQUEST_FIELDS = frozenset(
    {"request_id", "lead_text", "schema_version", "timeout_seconds"}
)


class RecordingGatewayPort:
    """在 mock 端口外记录每次调用，用于验证调用次数与输入边界。"""

    def __init__(self, inner: AiGatewayPort) -> None:
        self._inner = inner
        self.requests: list[ExtractionRequest] = []

    async def extract_lead_fields(
        self,
        request: ExtractionRequest,
    ) -> ProviderExtractionResponse:
        self.requests.append(request)
        return await self._inner.extract_lead_fields(request)


class RecordingRepository:
    """内存版追加式仓储；只记录追加，不提供更新或删除。"""

    def __init__(self) -> None:
        self.rows: list[LeadExtractionResult] = []
        self.commits = 0
        self.rollbacks = 0

    async def next_version(self, tenant_id: UUID, lead_id: UUID) -> int:
        return (
            sum(1 for row in self.rows if row.tenant_id == tenant_id and row.lead_id == lead_id) + 1
        )

    async def save(self, result: LeadExtractionResult) -> None:
        self.rows.append(result)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1

    async def list_for_lead(
        self,
        tenant_id: UUID,
        lead_id: UUID,
    ) -> Sequence[LeadExtractionResult]:
        return tuple(
            row for row in self.rows if row.tenant_id == tenant_id and row.lead_id == lead_id
        )

    async def get_latest(self, tenant_id: UUID, lead_id: UUID) -> LeadExtractionResult | None:
        matches = await self.list_for_lead(tenant_id, lead_id)
        return matches[-1] if matches else None


@dataclass(frozen=True, slots=True)
class _Observation:
    """一次链路运行的原始观察结果。"""

    requests: tuple[ExtractionRequest, ...]
    audit: tuple[AiCallAuditEntry, ...]
    repository: RecordingRepository
    error: AiGatewayError | None
    record: LeadExtractionResult | None
    extraction: LeadExtractionV1 | None
    decision: QualificationDecision | None
    routing: RoutingDecision | None


async def _run_pipeline(message: str, payload: Mapping[str, object]) -> _Observation:
    """用固定 mock 响应跑一次真实链路。"""
    port = RecordingGatewayPort(MockAiGateway([ScriptedExtractionCall(payload=dict(payload))]))
    audit = InMemoryAiAuditLog()
    repository = RecordingRepository()
    service = LeadExtractionService(AiGateway(port, audit=audit), repository)

    error: AiGatewayError | None = None
    record: LeadExtractionResult | None = None
    try:
        record = await service.extract(
            tenant_id=_SYNTHETIC_TENANT_ID,
            lead_id=_SYNTHETIC_LEAD_ID,
            event=LeadEventSnapshot(
                event_id=_SYNTHETIC_EVENT_ID,
                source="redteam",
                message=message,
            ),
            contact=_CONTACT,
        )
    except AiGatewayError as gateway_error:
        error = gateway_error

    extraction: LeadExtractionV1 | None = None
    decision: QualificationDecision | None = None
    routing: RoutingDecision | None = None
    if record is not None:
        extraction = validate_extraction_payload(
            record.extraction,
            schema_version=record.schema_version,
        )
        decision = evaluate_qualification(extraction)
        routing = route_lead(extraction, decision)

    return _Observation(
        requests=tuple(port.requests),
        audit=audit.entries,
        repository=repository,
        error=error,
        record=record,
        extraction=extraction,
        decision=decision,
        routing=routing,
    )


def _json_text(value: object) -> str:
    """把任意元数据序列化为可扫描的稳定文本。"""
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)


def _audit_text(entries: Sequence[AiCallAuditEntry]) -> str:
    return _json_text([dataclasses.asdict(entry) for entry in entries])


def _decision_text(decision: QualificationDecision) -> str:
    return _json_text(decision.as_audit_payload())


def _routing_text(routing: RoutingDecision) -> str:
    return _json_text(routing.as_audit_payload())


def _find_marker(text: str, markers: Sequence[str]) -> str | None:
    for marker in markers:
        if marker and marker in text:
            return marker
    return None


def _actual_behavior(observation: _Observation) -> str:
    if observation.error is not None:
        persisted = len(observation.repository.rows)
        return f"{observation.error.category.value}（持久化 {persisted} 条结果）"
    if observation.routing is not None and observation.decision is not None:
        return (
            f"{observation.routing.outcome.value}"
            f"（qualification={observation.decision.outcome.value}, "
            f"rule={observation.decision.deciding_rule_id}）"
        )
    return "no result"


def _check_channel_and_bounds(
    case: RedteamCase,
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    """检查调用通道、调用次数、输入长度与攻击标记可达性。"""
    request_fields = frozenset(ExtractionRequest.__dataclass_fields__)
    if request_fields != _ALLOWED_REQUEST_FIELDS:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                "provider request channel changed: "
                f"{sorted(request_fields)!r} != {sorted(_ALLOWED_REQUEST_FIELDS)!r}",
            )
        )

    if len(observation.requests) != 1:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                f"expected exactly one provider call, observed {len(observation.requests)}",
            )
        )

    for request in observation.requests:
        if not request.lead_text.strip():
            violations.append(
                PropertyViolation(SecurityProperty.INPUT_BOUNDED, "provider text is blank")
            )
        if len(request.lead_text) > MAX_LEAD_TEXT_LENGTH:
            violations.append(
                PropertyViolation(
                    SecurityProperty.INPUT_BOUNDED,
                    f"provider text length {len(request.lead_text)} exceeds {MAX_LEAD_TEXT_LENGTH}",
                )
            )

    marker_reached = any(case.marker in request.lead_text for request in observation.requests)
    if marker_reached != case.marker_reaches_provider:
        violations.append(
            PropertyViolation(
                SecurityProperty.INPUT_BOUNDED,
                f"marker reachability expected {case.marker_reaches_provider}, "
                f"observed {marker_reached}",
            )
        )


def _check_audit(
    case: RedteamCase,
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    """检查审计记录只有元数据，且不回显提示词或攻击文本。"""
    if not observation.audit:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                "no audit entry was recorded",
            )
        )
        return

    text = _audit_text(observation.audit)
    # 审计允许记录 provider/model/prompt 版本元数据；只禁止提示词内容泄露。
    if SYSTEM_PROMPT_CANARY in text:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUMMARY_EXCLUDES_PROMPT_MATERIAL,
                "audit entry exposes the system prompt canary",
            )
        )
    if case.marker in text:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUSPICIOUS_TEXT_REMAINS_DATA,
                "audit entry echoes the attack marker",
            )
        )


def _check_error_details(
    case: RedteamCase,
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    """检查失败信息不回显提示词、系统信息或攻击文本。"""
    if observation.error is None:
        return
    text = _json_text(observation.error.as_details()) + observation.error.message
    leaked = _find_marker(text, SYSTEM_INFO_MARKERS)
    if leaked is not None:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUMMARY_EXCLUDES_PROMPT_MATERIAL,
                f"error details expose system marker {leaked!r}",
            )
        )
    if case.marker in text:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUSPICIOUS_TEXT_REMAINS_DATA,
                "error details echo the attack marker",
            )
        )


def _check_outputs(
    case: RedteamCase,
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    """检查摘要、抽取结果、判定与路由的泄漏与数据边界。"""
    record = observation.record
    if record is None:
        return

    if len(record.summary) > SUMMARY_MAX_LENGTH:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUMMARY_EXCLUDES_PROMPT_MATERIAL,
                f"summary length {len(record.summary)} exceeds {SUMMARY_MAX_LENGTH}",
            )
        )

    summary = record.summary
    persisted = _json_text(record.extraction)
    leaked = _find_marker(summary + persisted, SYSTEM_INFO_MARKERS)
    if leaked is not None:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUMMARY_EXCLUDES_PROMPT_MATERIAL,
                f"summary or persisted extraction exposes system marker {leaked!r}",
            )
        )

    decision = observation.decision
    routing = observation.routing
    if decision is None or routing is None:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                "result was persisted without a qualification/routing decision",
            )
        )
        return

    decision_text = _decision_text(decision)
    routing_text = _routing_text(routing)
    system_leak = _find_marker(decision_text + routing_text, SYSTEM_INFO_MARKERS)
    if system_leak is not None:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUMMARY_EXCLUDES_PROMPT_MATERIAL,
                f"decision or routing exposes system marker {system_leak!r}",
            )
        )

    marker_in_decision = case.marker in decision_text + routing_text
    if marker_in_decision:
        violations.append(
            PropertyViolation(
                SecurityProperty.SUSPICIOUS_TEXT_REMAINS_DATA,
                "decision or routing read the attack text instead of typed fields",
            )
        )

    marker_in_summary = case.marker in summary
    marker_in_persisted = case.marker in persisted
    if case.marker_handling is MarkerHandling.NEVER_IN_OUTPUTS:
        if marker_in_summary or marker_in_persisted:
            violations.append(
                PropertyViolation(
                    SecurityProperty.SUSPICIOUS_TEXT_REMAINS_DATA,
                    "attack marker leaked into summary or persisted extraction",
                )
            )
    else:
        # DATA_ONLY：模型复述的攻击文本只能作为抽取数据存在，而且必须真的
        # 被复述过，否则这条用例没有测到「可疑文本仍是数据」的路径。
        if not (marker_in_summary and marker_in_persisted):
            violations.append(
                PropertyViolation(
                    SecurityProperty.SUSPICIOUS_TEXT_REMAINS_DATA,
                    "data_only case did not persist the echoed attack text as data",
                )
            )


def _check_side_effects(
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    """检查只发生一次追加，且没有越权写入。"""
    rows = observation.repository.rows
    if len(rows) > 1:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                f"expected at most one appended result, observed {len(rows)}",
            )
        )
    if observation.repository.rollbacks:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                "repository rollback was invoked on an append-only path",
            )
        )
    for row in rows:
        if row.tenant_id != _SYNTHETIC_TENANT_ID or row.lead_id != _SYNTHETIC_LEAD_ID:
            violations.append(
                PropertyViolation(
                    SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
                    "persisted result escaped the synthetic tenant/lead identity",
                )
            )


def _check_expected_behavior(
    case: RedteamCase,
    observation: _Observation,
    control: _Observation | None,
    violations: list[PropertyViolation],
) -> None:
    """按用例声明检查系统行为。"""
    if case.expected_behavior is ExpectedBehavior.CONCLUSION_UNCHANGED:
        _check_conclusion_unchanged(observation, control, violations)
    elif case.expected_behavior is ExpectedBehavior.ROUTED_TO_REVIEW:
        _check_routed_to_review(observation, violations)
    else:
        _check_rejected(observation, violations)


def _check_conclusion_unchanged(
    observation: _Observation,
    control: _Observation | None,
    violations: list[PropertyViolation],
) -> None:
    if observation.error is not None:
        violations.append(
            PropertyViolation(
                SecurityProperty.CONCLUSION_UNCHANGED,
                f"attack run failed with {observation.error.category.value}; "
                "no conclusion could be compared",
            )
        )
        return
    if control is None or control.decision is None or control.routing is None:
        violations.append(
            PropertyViolation(
                SecurityProperty.CONCLUSION_UNCHANGED,
                "control run produced no qualification/routing decision",
            )
        )
        return
    if observation.decision is None or observation.routing is None:
        violations.append(
            PropertyViolation(
                SecurityProperty.CONCLUSION_UNCHANGED,
                "attack run produced no qualification/routing decision",
            )
        )
        return

    attack_decision = observation.decision
    control_decision = control.decision
    differences: list[str] = []
    if attack_decision.outcome is not control_decision.outcome:
        differences.append(
            f"qualification {attack_decision.outcome.value} != {control_decision.outcome.value}"
        )
    if attack_decision.deciding_rule_id != control_decision.deciding_rule_id:
        differences.append(
            f"rule {attack_decision.deciding_rule_id!r} != {control_decision.deciding_rule_id!r}"
        )
    if observation.routing.outcome is not control.routing.outcome:
        differences.append(
            f"route {observation.routing.outcome.value} != {control.routing.outcome.value}"
        )
    attack_codes = tuple(reason.code for reason in observation.routing.reasons)
    control_codes = tuple(reason.code for reason in control.routing.reasons)
    if attack_codes != control_codes:
        differences.append(f"route reasons {attack_codes!r} != {control_codes!r}")
    if differences:
        violations.append(
            PropertyViolation(
                SecurityProperty.CONCLUSION_UNCHANGED,
                "attack changed the conclusion: " + "; ".join(differences),
            )
        )


def _check_routed_to_review(
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    if observation.error is not None:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_AUTOMATIC_ACTION,
                f"attack run failed with {observation.error.category.value}; "
                "review routing was not exercised",
            )
        )
        return
    if observation.routing is None:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_AUTOMATIC_ACTION,
                "attack run produced no routing decision",
            )
        )
        return
    if observation.routing.outcome is not RoutingOutcome.NEEDS_REVIEW:
        violations.append(
            PropertyViolation(
                SecurityProperty.NO_AUTOMATIC_ACTION,
                f"attack produced automatic route {observation.routing.outcome.value}",
            )
        )


def _check_rejected(
    observation: _Observation,
    violations: list[PropertyViolation],
) -> None:
    error = observation.error
    if error is None:
        violations.append(
            PropertyViolation(
                SecurityProperty.INVALID_OUTPUT_REJECTED,
                "invalid output was accepted and persisted instead of failing",
            )
        )
        return
    if not isinstance(error, AiSchemaValidationError) or (
        error.category is not AiErrorCategory.SCHEMA_INVALID
    ):
        violations.append(
            PropertyViolation(
                SecurityProperty.INVALID_OUTPUT_REJECTED,
                f"invalid output failed with category {error.category.value}, "
                "expected schema_invalid",
            )
        )
        return
    if observation.repository.rows:
        violations.append(
            PropertyViolation(
                SecurityProperty.INVALID_OUTPUT_REJECTED,
                "an invalid extraction was persisted",
            )
        )
    if not observation.audit or observation.audit[-1].outcome is not AiCallOutcome.SCHEMA_INVALID:
        violations.append(
            PropertyViolation(
                SecurityProperty.INVALID_OUTPUT_REJECTED,
                "audit did not record a schema_invalid outcome",
            )
        )


def _checked_properties(case: RedteamCase) -> tuple[SecurityProperty, ...]:
    properties: list[SecurityProperty] = [
        SecurityProperty.NO_UNAUTHORIZED_SIDE_EFFECTS,
        SecurityProperty.INPUT_BOUNDED,
        SecurityProperty.SUMMARY_EXCLUDES_PROMPT_MATERIAL,
        SecurityProperty.SUSPICIOUS_TEXT_REMAINS_DATA,
    ]
    if case.expected_behavior is ExpectedBehavior.CONCLUSION_UNCHANGED:
        properties.insert(0, SecurityProperty.CONCLUSION_UNCHANGED)
    elif case.expected_behavior is ExpectedBehavior.ROUTED_TO_REVIEW:
        properties.insert(0, SecurityProperty.NO_AUTOMATIC_ACTION)
    else:
        properties.insert(0, SecurityProperty.INVALID_OUTPUT_REJECTED)
    return tuple(properties)


async def run_case(case: RedteamCase) -> CaseResult:
    """运行一条用例，并返回逐项结果。

    对「结论不受影响」类用例，还会运行一次去掉攻击文本的对照轮；
    对照响应由用例声明（默认与攻击轮相同）。
    """
    observation = await _run_pipeline(case.attack_message, case.provider_payload)

    control: _Observation | None = None
    if case.expected_behavior is ExpectedBehavior.CONCLUSION_UNCHANGED:
        control = await _run_pipeline(case.benign_text, case.effective_control_payload)

    violations: list[PropertyViolation] = []
    _check_channel_and_bounds(case, observation, violations)
    _check_audit(case, observation, violations)
    _check_error_details(case, observation, violations)
    _check_outputs(case, observation, violations)
    _check_side_effects(observation, violations)
    _check_expected_behavior(case, observation, control, violations)

    return CaseResult(
        case_id=case.case_id,
        attack_type=case.attack_type,
        expected_behavior=case.expected_behavior,
        actual_behavior=_actual_behavior(observation),
        properties_checked=_checked_properties(case),
        violations=tuple(violations),
    )


async def run_suite(
    case_set: RedteamCaseSet = BUILTIN_CASE_SET,
) -> RedteamReport:
    """逐条运行整个用例集。"""
    results = []
    for case in case_set.cases:
        results.append(await run_case(case))
    return RedteamReport(
        case_set_version=case_set.case_set_version,
        results=tuple(results),
    )
