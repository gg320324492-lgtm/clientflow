"""评测报告模型、门槛判定与人类可读摘要（CF-055）。

结构化报告是唯一事实来源：每个指标都带分子与分母，每个门槛都记录方向与
阈值，``failures`` 只从实际门槛判定结果派生。人类可读摘要由同一份报告
渲染，二者不会出现数字不一致。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from evals.harness.gates import EvaluationGates, MaximumRateGate, MinimumRateGate

REPORT_VERSION: Final = "cf055_evaluation_report.v1"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MetricValue(_FrozenModel):
    """一个指标的实际计数。``value`` 在分母为零时为 ``None``。"""

    numerator: Annotated[int, Field(ge=0)]
    denominator: Annotated[int, Field(ge=0)]
    value: float | None

    @model_validator(mode="after")
    def _validate_counts(self) -> Self:
        if self.numerator > self.denominator:
            raise ValueError("metric numerator must not exceed denominator")
        if self.denominator == 0 and self.value is not None:
            raise ValueError("value must be None when denominator is zero")
        return self

    @classmethod
    def from_counts(cls, numerator: int, denominator: int) -> MetricValue:
        if numerator < 0 or denominator < 0 or numerator > denominator:
            raise ValueError("invalid metric counts")
        return cls(
            numerator=numerator,
            denominator=denominator,
            value=None if denominator == 0 else numerator / denominator,
        )


class FieldAccuracyReport(_FrozenModel):
    """字段级准确率：总体与按字段分别统计。"""

    overall: MetricValue
    per_field: dict[str, MetricValue]


class EvaluationMetrics(_FrozenModel):
    """本框架必须输出的五项指标。"""

    schema_valid_rate: MetricValue
    field_accuracy: FieldAccuracyReport
    qualification_agreement: MetricValue
    needs_review_recall: MetricValue
    false_qualified_rate: MetricValue


class GateResult(_FrozenModel):
    """一个门槛的判定结果。``failure_reason`` 只在未通过时出现。"""

    name: str
    metric: MetricValue
    direction: Literal["minimum", "maximum"]
    limit: float
    passed: bool
    failure_reason: str | None = None

    @model_validator(mode="after")
    def _validate_failure_reason(self) -> Self:
        if self.passed and self.failure_reason is not None:
            raise ValueError("a passing gate must not carry a failure reason")
        if not self.passed and self.failure_reason is None:
            raise ValueError("a failing gate must carry a failure reason")
        return self


class DatasetSummary(_FrozenModel):
    dataset_version: str
    format_version: str
    description: str
    purpose: str
    created_at: datetime
    split: Literal["development", "locked_test"]
    sample_count: int
    digest_sha256: str


class VersionsSummary(_FrozenModel):
    extraction_schema_version: str
    qualification_policy_version: str
    routing_policy_version: str
    gates_version: str
    provider: str
    model_id: str
    prompt_version: str


class RunSummary(_FrozenModel):
    started_at: datetime
    finished_at: datetime
    duration_ms: int
    sample_count: int
    audit_entry_count: int
    gateway_latency_ms_total: int
    input_tokens: int | None
    output_tokens: int | None


class SampleReport(_FrozenModel):
    """逐样本追踪，便于复核每个指标的分子与分母。"""

    sample_id: str
    schema_valid: bool
    error_category: str | None = None
    qualification_outcome: str | None = None
    routing_outcome: str | None = None
    expected_qualification_outcome: str | None = None
    summary: str | None = None
    latency_ms: int | None = None
    matched_fields: tuple[str, ...] = ()
    mismatched_fields: tuple[str, ...] = ()


class EvaluationReport(_FrozenModel):
    report_version: Literal["cf055_evaluation_report.v1"]
    dataset: DatasetSummary
    versions: VersionsSummary
    run: RunSummary
    metrics: EvaluationMetrics
    gates: tuple[GateResult, ...]
    failures: tuple[GateResult, ...]
    verdict: Literal["pass", "fail"]
    errors_by_category: dict[str, int]
    samples: tuple[SampleReport, ...]


def evaluate_minimum_gate(name: str, metric: MetricValue, gate: MinimumRateGate) -> GateResult:
    """按下限门槛判定；分母为零视为未通过（不能无证据放行）。"""
    if metric.denominator == 0 or metric.value is None:
        return GateResult(
            name=name,
            metric=metric,
            direction="minimum",
            limit=gate.min_rate,
            passed=False,
            failure_reason="分母为 0：没有可评分样本，下限门槛无法满足",
        )
    passed = metric.value >= gate.min_rate
    return GateResult(
        name=name,
        metric=metric,
        direction="minimum",
        limit=gate.min_rate,
        passed=passed,
        failure_reason=None
        if passed
        else f"实测 {_format_rate(metric.value)} 低于下限 {_format_rate(gate.min_rate)}",
    )


def evaluate_maximum_gate(name: str, metric: MetricValue, gate: MaximumRateGate) -> GateResult:
    """按上限门槛判定；分母为零视为未通过（不能无证据放行）。"""
    if metric.denominator == 0 or metric.value is None:
        return GateResult(
            name=name,
            metric=metric,
            direction="maximum",
            limit=gate.max_rate,
            passed=False,
            failure_reason="分母为 0：没有可评分样本，上限门槛无法满足",
        )
    passed = metric.value <= gate.max_rate
    return GateResult(
        name=name,
        metric=metric,
        direction="maximum",
        limit=gate.max_rate,
        passed=passed,
        failure_reason=None
        if passed
        else f"实测 {_format_rate(metric.value)} 高于上限 {_format_rate(gate.max_rate)}",
    )


def evaluate_gates(
    metrics: EvaluationMetrics,
    gates: EvaluationGates,
) -> tuple[tuple[GateResult, ...], tuple[GateResult, ...]]:
    """返回 ``(全部门槛结果, 未达标项)``，顺序固定。"""
    results: list[GateResult] = [
        evaluate_minimum_gate(
            "schema_valid_rate", metrics.schema_valid_rate, gates.schema_valid_rate
        ),
        evaluate_minimum_gate(
            "field_accuracy.overall",
            metrics.field_accuracy.overall,
            gates.field_accuracy_overall,
        ),
    ]
    for field_name, field_gate in gates.field_accuracy_per_field.items():
        results.append(
            evaluate_minimum_gate(
                f"field_accuracy.{field_name}",
                metrics.field_accuracy.per_field[field_name],
                field_gate,
            )
        )
    results.extend(
        (
            evaluate_minimum_gate(
                "qualification_agreement",
                metrics.qualification_agreement,
                gates.qualification_agreement,
            ),
            evaluate_minimum_gate(
                "needs_review_recall",
                metrics.needs_review_recall,
                gates.needs_review_recall,
            ),
            evaluate_maximum_gate(
                "false_qualified_rate",
                metrics.false_qualified_rate,
                gates.false_qualified_rate,
            ),
        )
    )
    failures = tuple(result for result in results if not result.passed)
    return tuple(results), failures


def _format_rate(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _format_counts(metric: MetricValue) -> str:
    return f"{metric.numerator}/{metric.denominator} = {_format_rate(metric.value)}"


def _format_gate(result: GateResult) -> str:
    symbol = "≥" if result.direction == "minimum" else "≤"
    status = "PASS" if result.passed else "FAIL"
    line = f"  {result.name:<32} {_format_counts(result.metric):<18} {symbol} {result.limit:.3f}  {status}"
    if result.failure_reason is not None:
        line += f"  ({result.failure_reason})"
    return line


def render_text(report: EvaluationReport) -> str:
    """渲染人类可读摘要；数字全部来自同一份结构化报告。"""
    lines = [
        "CF-055 AI 评测报告",
        (
            f"数据集: {report.dataset.dataset_version} "
            f"({report.dataset.sample_count} 条, split={report.dataset.split}, "
            f"digest={report.dataset.digest_sha256[:12]}…)"
        ),
        (
            "版本: "
            f"schema={report.versions.extraction_schema_version}, "
            f"qualification={report.versions.qualification_policy_version}, "
            f"routing={report.versions.routing_policy_version}, "
            f"gates={report.versions.gates_version}"
        ),
        (
            "运行: "
            f"started={report.run.started_at.isoformat()}, "
            f"finished={report.run.finished_at.isoformat()}, "
            f"duration_ms={report.run.duration_ms}, "
            f"audit_entries={report.run.audit_entry_count}"
        ),
        (
            "成本/延迟: "
            f"gateway_latency_ms_total={report.run.gateway_latency_ms_total}, "
            f"input_tokens={report.run.input_tokens}, "
            f"output_tokens={report.run.output_tokens}"
        ),
        "门槛结果:",
    ]
    lines.extend(_format_gate(result) for result in report.gates)
    if report.errors_by_category:
        breakdown = ", ".join(
            f"{category}={count}" for category, count in report.errors_by_category.items()
        )
        lines.append(f"网关错误分布: {breakdown}")
    lines.append(f"结论: {'PASS' if report.verdict == 'pass' else 'FAIL'}")
    if report.failures:
        lines.append("未达标项:")
        lines.extend(f"  - {failure.name}: {failure.failure_reason}" for failure in report.failures)
    return "\n".join(lines)


def write_report(report: EvaluationReport, path: Path) -> None:
    """把结构化报告写入 JSON 文件（UTF-8，稳定缩进）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = report.model_dump(mode="json")
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
