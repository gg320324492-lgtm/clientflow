"""评测运行器：mock 网关 → CF-051 抽取 → CF-052 判定（CF-055）。

每条样本都走真实的生产代码路径，只把供应商替换成按样本脚本化的
:class:`~backend.leads.qualification.mock.MockAiGateway`：

* 网关负责超时、Schema 校验、错误分类与审计；
* ``build_lead_summary`` 生成 CF-051 的有界摘要；
* ``evaluate_qualification`` 跑 CF-052 的确定性判定；
* ``route_lead`` 跑 CF-053 的路由，用于计算复核召回与误判合格率。

所有指标都从本次运行的逐样本结果累计，没有任何预置数值。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final
from uuid import UUID, uuid5

from backend.leads.qualification.audit import InMemoryAiAuditLog
from backend.leads.qualification.errors import (
    AiErrorCategory,
    AiGatewayError,
    AiPermanentError,
    AiRateLimitedError,
    AiSchemaValidationError,
    AiTimeoutError,
    AiUnavailableError,
)
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.mock import (
    SYNTHETIC_MODEL_ID,
    SYNTHETIC_PROMPT_VERSION,
    SYNTHETIC_PROVIDER,
    MockAiGateway,
    ScriptedExtractionCall,
)
from backend.leads.qualification.policy import (
    QualificationOutcome,
    QualificationPolicyError,
    evaluate_qualification,
    resolve_policy,
)
from backend.leads.qualification.routing import (
    RoutingOutcome,
    RoutingPolicyError,
    resolve_routing_policy,
)
from backend.leads.qualification.routing import (
    route_lead as route_extraction,
)
from backend.leads.qualification.schema import (
    SUPPORTED_EXTRACTION_SCHEMA_VERSIONS,
    LeadExtractionV1,
)
from backend.leads.qualification.summary import build_lead_summary
from evals.harness.dataset import (
    FIELD_NAMES,
    SCALAR_FIELD_NAMES,
    ErrorMockResponse,
    EvaluationDataset,
    EvaluationSample,
    PayloadMockResponse,
)
from evals.harness.gates import EvaluationGates
from evals.harness.report import (
    REPORT_VERSION,
    DatasetSummary,
    EvaluationMetrics,
    EvaluationReport,
    FieldAccuracyReport,
    MetricValue,
    RunSummary,
    SampleReport,
    VersionsSummary,
    evaluate_gates,
)

EVALUATOR_VERSION: Final = "cf055_evaluator.v1"
"""运行器语义版本；指标定义变化时升级。"""

_REQUEST_NAMESPACE: Final = UUID("7b4d8f2a-6c1e-5a93-b2f0-9d3e8c7a1b45")
"""用固定命名空间派生每条样本的 request_id，保证重复运行可对齐。"""

_ERROR_BY_CATEGORY: Final[dict[AiErrorCategory, type[AiGatewayError]]] = {
    AiErrorCategory.SCHEMA_INVALID: AiSchemaValidationError,
    AiErrorCategory.TIMEOUT: AiTimeoutError,
    AiErrorCategory.RATE_LIMITED: AiRateLimitedError,
    AiErrorCategory.UNAVAILABLE: AiUnavailableError,
    AiErrorCategory.PERMANENT: AiPermanentError,
}


class EvaluationRunError(RuntimeError):
    """数据集与当前构建不兼容，或策略版本无法解析。"""


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class _Tally:
    """带分子/分母的计数器；分母只统计可评分样本。"""

    numerator: int = 0
    denominator: int = 0

    def record(self, matched: bool) -> None:
        self.denominator += 1
        if matched:
            self.numerator += 1

    def to_metric(self) -> MetricValue:
        return MetricValue.from_counts(self.numerator, self.denominator)


@dataclass(slots=True)
class _Counters:
    schema_valid: _Tally = field(default_factory=_Tally)
    field_overall: _Tally = field(default_factory=_Tally)
    field_per_field: dict[str, _Tally] = field(
        default_factory=lambda: {name: _Tally() for name in FIELD_NAMES}
    )
    qualification_agreement: _Tally = field(default_factory=_Tally)
    needs_review_recall: _Tally = field(default_factory=_Tally)
    false_qualified: _Tally = field(default_factory=_Tally)


def _normalize_text(value: str) -> str:
    """比较前折叠空白并忽略大小写；不做模糊匹配。"""
    return " ".join(value.split()).casefold()


def _scalar_matches(expected: str | None, actual: str | None) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    return _normalize_text(expected) == _normalize_text(actual)


def _key_needs_matches(expected: tuple[str, ...] | None, actual: tuple[str, ...]) -> bool:
    """``key_needs`` 按集合比较：顺序与重复不影响准确率。"""
    expected_set = {_normalize_text(item) for item in (expected or ())}
    actual_set = {_normalize_text(item) for item in actual}
    return expected_set == actual_set


def _actual_scalar(extraction: LeadExtractionV1, field_name: str) -> str | None:
    if field_name not in SCALAR_FIELD_NAMES:  # pragma: no cover - 调用方已限制
        raise ValueError(f"not a scalar field: {field_name}")
    extracted = getattr(extraction, field_name)
    value: str | None = extracted.value
    return value


def _score_fields(
    sample: EvaluationSample,
    extraction: LeadExtractionV1,
    counters: _Counters,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    matched: list[str] = []
    mismatched: list[str] = []
    for field_name in FIELD_NAMES:
        if field_name not in sample.expectations.fields:
            continue
        expected = sample.expectations.fields[field_name]
        if field_name == "key_needs":
            is_match = _key_needs_matches(
                expected if isinstance(expected, tuple) else None,
                extraction.key_needs,
            )
        else:
            is_match = _scalar_matches(
                expected if isinstance(expected, str) else None,
                _actual_scalar(extraction, field_name),
            )
        counters.field_overall.record(is_match)
        counters.field_per_field[field_name].record(is_match)
        (matched if is_match else mismatched).append(field_name)
    return tuple(matched), tuple(mismatched)


def _scripted_error(category: AiErrorCategory) -> AiGatewayError:
    error_type = _ERROR_BY_CATEGORY[category]
    return error_type(f"scripted synthetic {category.value} response")


def _mock_gateway(sample: EvaluationSample) -> MockAiGateway:
    response = sample.mock_response
    if isinstance(response, PayloadMockResponse):
        call = ScriptedExtractionCall(payload=response.payload)
    else:
        error_response: ErrorMockResponse = response
        call = ScriptedExtractionCall(error=_scripted_error(error_response.error_category))
    return MockAiGateway([call])


def _request_id(dataset_version: str, sample_id: str) -> UUID:
    return uuid5(_REQUEST_NAMESPACE, f"{dataset_version}:{sample_id}")


def _build_metrics(counters: _Counters) -> EvaluationMetrics:
    return EvaluationMetrics(
        schema_valid_rate=counters.schema_valid.to_metric(),
        field_accuracy=FieldAccuracyReport(
            overall=counters.field_overall.to_metric(),
            per_field={name: counters.field_per_field[name].to_metric() for name in FIELD_NAMES},
        ),
        qualification_agreement=counters.qualification_agreement.to_metric(),
        needs_review_recall=counters.needs_review_recall.to_metric(),
        false_qualified_rate=counters.false_qualified.to_metric(),
    )


async def run_evaluation(
    dataset: EvaluationDataset,
    gates: EvaluationGates,
    *,
    now: Callable[[], datetime] = _utcnow,
) -> EvaluationReport:
    """运行一次完整评测并返回结构化报告。

    运行器不写数据库、不访问网络、不读取真实客户数据。相同的数据集、
    策略版本与门槛配置会得到相同的指标；只有运行时间与延迟字段会变化。
    """
    manifest = dataset.manifest
    if manifest.extraction_schema_version not in SUPPORTED_EXTRACTION_SCHEMA_VERSIONS:
        raise EvaluationRunError(
            f"数据集要求不支持的抽取 Schema 版本: {manifest.extraction_schema_version!r}"
        )
    try:
        qualification_policy = resolve_policy(manifest.qualification_policy_version)
    except QualificationPolicyError as exc:
        raise EvaluationRunError(
            f"无法解析判定策略版本 {manifest.qualification_policy_version!r}"
        ) from exc
    try:
        routing_policy = resolve_routing_policy(manifest.routing_policy_version)
    except RoutingPolicyError as exc:
        raise EvaluationRunError(
            f"无法解析路由策略版本 {manifest.routing_policy_version!r}"
        ) from exc

    started_at = now()
    started = time.perf_counter()
    audit = InMemoryAiAuditLog()
    counters = _Counters()
    samples: list[SampleReport] = []
    errors_by_category: dict[str, int] = {}
    input_tokens = 0
    output_tokens = 0
    usage_seen = False

    for sample in dataset.samples:
        sample_gateway = AiGateway(
            _mock_gateway(sample),
            audit=audit,
        )
        request_id = _request_id(manifest.dataset_version, sample.sample_id)
        expected_outcome = sample.expectations.qualification_outcome
        try:
            result = await sample_gateway.extract_lead_fields(
                sample.source_text,
                request_id=request_id,
                schema_version=manifest.extraction_schema_version,
            )
        except AiGatewayError as exc:
            category = exc.category.value
            errors_by_category[category] = errors_by_category.get(category, 0) + 1
            counters.schema_valid.record(False)
            samples.append(
                SampleReport(
                    sample_id=sample.sample_id,
                    schema_valid=False,
                    error_category=category,
                    expected_qualification_outcome=None
                    if expected_outcome is None
                    else expected_outcome.value,
                )
            )
            continue

        counters.schema_valid.record(True)
        extraction = result.extraction
        summary = build_lead_summary(extraction)
        decision = evaluate_qualification(extraction, policy=qualification_policy)
        routing = route_extraction(extraction, decision, policy=routing_policy)

        matched_fields, mismatched_fields = _score_fields(sample, extraction, counters)

        if expected_outcome is not None:
            counters.qualification_agreement.record(decision.outcome is expected_outcome)
            if expected_outcome is QualificationOutcome.NEEDS_REVIEW:
                counters.needs_review_recall.record(routing.outcome is RoutingOutcome.NEEDS_REVIEW)
            if expected_outcome is not QualificationOutcome.QUALIFIED:
                counters.false_qualified.record(routing.outcome is RoutingOutcome.AUTO_QUALIFIED)

        if result.usage is not None and result.usage.input_tokens is not None:
            input_tokens += result.usage.input_tokens
            usage_seen = True
        if result.usage is not None and result.usage.output_tokens is not None:
            output_tokens += result.usage.output_tokens

        samples.append(
            SampleReport(
                sample_id=sample.sample_id,
                schema_valid=True,
                qualification_outcome=decision.outcome.value,
                routing_outcome=routing.outcome.value,
                expected_qualification_outcome=None
                if expected_outcome is None
                else expected_outcome.value,
                summary=summary,
                latency_ms=result.latency_ms,
                matched_fields=matched_fields,
                mismatched_fields=mismatched_fields,
            )
        )

    finished_at = now()
    duration_ms = round((time.perf_counter() - started) * 1000)
    metrics = _build_metrics(counters)
    gate_results, failures = evaluate_gates(metrics, gates)

    return EvaluationReport(
        report_version=REPORT_VERSION,
        dataset=DatasetSummary(
            dataset_version=manifest.dataset_version,
            format_version=dataset.format_version,
            description=manifest.description,
            purpose=manifest.purpose,
            created_at=manifest.created_at,
            split=manifest.split,
            sample_count=len(dataset.samples),
            digest_sha256=dataset.digest_sha256(),
        ),
        versions=VersionsSummary(
            extraction_schema_version=manifest.extraction_schema_version,
            qualification_policy_version=manifest.qualification_policy_version,
            routing_policy_version=manifest.routing_policy_version,
            gates_version=gates.gates_version,
            provider=SYNTHETIC_PROVIDER,
            model_id=SYNTHETIC_MODEL_ID,
            prompt_version=SYNTHETIC_PROMPT_VERSION,
        ),
        run=RunSummary(
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            sample_count=len(dataset.samples),
            audit_entry_count=len(audit.entries),
            gateway_latency_ms_total=sum(entry.latency_ms for entry in audit.entries),
            input_tokens=input_tokens if usage_seen else None,
            output_tokens=output_tokens if usage_seen else None,
        ),
        metrics=metrics,
        gates=gate_results,
        failures=failures,
        verdict="pass" if not failures else "fail",
        errors_by_category=dict(sorted(errors_by_category.items())),
        samples=tuple(samples),
    )
