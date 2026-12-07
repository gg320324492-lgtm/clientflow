"""验收指标口径目录与一致性校验（CF-117）。

CF-055 的指标计算在 ``evals/harness/runner.py`` 与 ``report.py`` 中，本模块
不重写任何计算，只在其上增加一层**机器可读的正式口径**：

* 每个指标有稳定 ID、含义、分子定义、分母定义、分母为 0 的处理方式，
  以及正式验收阈值及其依据；
* 校验入口会比较「目录声明的指标集合」与「运行器实际输出的指标集合」，
  两个方向都不允许有差集——目录漏列或运行器少算都会失败；
* 门槛配置只能引用目录中已声明的指标，并且阈值必须与目录中的正式口径
  一致，防止门槛悄悄放宽。

指标 ID 的命名约定：

* 五个整体指标直接使用运行器报告中的键名；
* 字段级指标使用 ``field_accuracy.<field>``，与 ``FIELD_NAMES`` 对应。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from evals.harness.dataset import FIELD_NAMES
from evals.harness.gates import EvaluationGates
from evals.harness.report import EvaluationMetrics

CATALOG_FORMAT_VERSION: Final = "cf117_metric_catalog.v1"
"""指标口径目录格式版本；不兼容变更必须升级此字符串。"""

_FAMILY_METRIC_IDS: Final = (
    "schema_valid_rate",
    "field_accuracy.overall",
    "qualification_agreement",
    "needs_review_recall",
    "false_qualified_rate",
)
"""不属于单一字段的整体指标 ID。"""

_METRIC_ID = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?$",
        max_length=64,
    ),
]
_TEXT = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]
_RATE = Annotated[float, Field(ge=0.0, le=1.0)]


def field_metric_id(field_name: str) -> str:
    """字段级指标的稳定 ID。"""
    return f"field_accuracy.{field_name}"


class _FrozenModel(BaseModel):
    """拒绝未知键并冻结实例。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


class MetricAcceptance(_FrozenModel):
    """指标的正式验收口径。

    ``direction`` 为 ``minimum`` 时要求实测值不低于 ``threshold``；
    为 ``maximum`` 时要求不高于 ``threshold``。``rationale`` 必须写明
    阈值依据，不能只给数字。
    """

    direction: Literal["minimum", "maximum"]
    threshold: _RATE
    rationale: _TEXT


class MetricDefinition(_FrozenModel):
    """一个指标的完整定义。"""

    metric_id: _METRIC_ID
    title: _TEXT
    description: _TEXT
    numerator: _TEXT
    denominator: _TEXT
    zero_denominator_policy: Literal["gate_fails"]
    acceptance: MetricAcceptance


class MetricCatalog(_FrozenModel):
    """一份完整的指标口径目录。"""

    catalog_version: str
    metrics: Annotated[tuple[MetricDefinition, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _validate_metric_ids(self) -> Self:
        ids = [metric.metric_id for metric in self.metrics]
        if len(set(ids)) != len(ids):
            raise ValueError("metric ids must be unique")
        return self

    def metric_ids(self) -> frozenset[str]:
        """目录声明的全部指标 ID。"""
        return frozenset(metric.metric_id for metric in self.metrics)

    def definition(self, metric_id: str) -> MetricDefinition:
        """按 ID 取指标定义；不存在时抛出 ``KeyError``。"""
        for metric in self.metrics:
            if metric.metric_id == metric_id:
                return metric
        raise KeyError(metric_id)


class CatalogLoadError(ValueError):
    """指标目录无法读取或不符合格式。"""


class MetricConsistencyError(ValueError):
    """目录指标集合与运行器实际指标集合不一致。"""


class GateBindingError(ValueError):
    """门槛引用了目录未声明的指标，或阈值偏离正式口径。"""


def load_metric_catalog(path: Path) -> MetricCatalog:
    """从 JSON 文件加载并严格校验一份指标目录。"""
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CatalogLoadError(f"无法读取指标目录 {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CatalogLoadError(f"指标目录不是合法 JSON {path}: {exc}") from exc

    try:
        return MetricCatalog.model_validate(raw)
    except ValidationError as exc:
        raise CatalogLoadError(f"指标目录格式校验失败 {path}: {exc}") from exc


def collect_runner_metric_ids(metrics: EvaluationMetrics) -> frozenset[str]:
    """从运行器实际产出的指标对象收集指标 ID。

    这是"运行器实际计算了哪些指标"的唯一来源：字段级指标来自报告中的
    ``per_field`` 键，而不是目录或常量，因此运行器少算一个字段也会被发现。
    """
    ids = set(_FAMILY_METRIC_IDS)
    ids.update(field_metric_id(name) for name in metrics.field_accuracy.per_field)
    return frozenset(ids)


def _gate_limits(gates: EvaluationGates) -> dict[str, tuple[str, float]]:
    """把门槛配置映射为 ``指标 ID -> (方向, 阈值)``。"""
    limits: dict[str, tuple[str, float]] = {
        "schema_valid_rate": ("minimum", gates.schema_valid_rate.min_rate),
        "field_accuracy.overall": ("minimum", gates.field_accuracy_overall.min_rate),
        "qualification_agreement": ("minimum", gates.qualification_agreement.min_rate),
        "needs_review_recall": ("minimum", gates.needs_review_recall.min_rate),
        "false_qualified_rate": ("maximum", gates.false_qualified_rate.max_rate),
    }
    for name, gate in gates.field_accuracy_per_field.items():
        limits[field_metric_id(name)] = ("minimum", gate.min_rate)
    return limits


def collect_gate_metric_ids(gates: EvaluationGates) -> frozenset[str]:
    """门槛配置实际引用的指标 ID。"""
    return frozenset(_gate_limits(gates))


def validate_metric_consistency(
    catalog: MetricCatalog,
    actual_metric_ids: frozenset[str],
) -> None:
    """校验目录与运行器的指标集合完全一致。

    * ``missing_declarations``：运行器算了但目录没声明——清单漏列；
    * ``not_computed``：目录声明了但运行器没算——运行器偷偷少算。

    两个方向都视为失败，避免只校验其中一个方向造成的恒真。
    """
    declared = catalog.metric_ids()
    missing_declarations = sorted(actual_metric_ids - declared)
    not_computed = sorted(declared - actual_metric_ids)
    problems: list[str] = []
    if missing_declarations:
        problems.append(f"目录漏列指标：{missing_declarations}")
    if not_computed:
        problems.append(f"运行器未计算目录指标：{not_computed}")
    if problems:
        raise MetricConsistencyError("指标集合不一致：" + "；".join(problems))


def validate_gate_bindings(catalog: MetricCatalog, gates: EvaluationGates) -> None:
    """校验门槛只引用目录中已声明的指标。"""
    undeclared = sorted(collect_gate_metric_ids(gates) - catalog.metric_ids())
    if undeclared:
        raise GateBindingError(f"门槛引用了未声明的指标：{undeclared}")


def validate_gate_thresholds(catalog: MetricCatalog, gates: EvaluationGates) -> None:
    """校验门槛的方向与阈值不偏离目录中的正式口径。

    允许门槛只启用目录指标的一个子集（例如只对三个关键字段设门槛），
    但一旦启用，阈值必须与目录一致，不能通过改门槛悄悄放宽验收。
    """
    problems: list[str] = []
    for metric_id, (direction, threshold) in sorted(_gate_limits(gates).items()):
        definition = catalog.definition(metric_id)
        acceptance = definition.acceptance
        if acceptance.direction != direction:
            problems.append(
                f"{metric_id} 方向不一致：门槛 {direction} != 目录 {acceptance.direction}"
            )
        if not math.isclose(acceptance.threshold, threshold, rel_tol=0.0, abs_tol=1e-12):
            problems.append(
                f"{metric_id} 阈值不一致：门槛 {threshold} != 目录 {acceptance.threshold}"
            )
    if problems:
        raise GateBindingError("门槛与正式口径不一致：" + "；".join(problems))


def expected_catalog_metric_ids() -> frozenset[str]:
    """目录在正常运行时应覆盖的完整指标集合，用于生成清单时自检。"""
    return frozenset(_FAMILY_METRIC_IDS) | frozenset(field_metric_id(name) for name in FIELD_NAMES)
