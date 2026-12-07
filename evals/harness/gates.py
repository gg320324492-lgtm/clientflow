"""显式验收门槛配置（CF-055）。

门槛必须来自配置文件，不能写死在运行器里。这样同一份数据集可以在不同
里程碑使用不同门槛重新判定，报告也会记录实际使用的 ``gates_version``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from evals.harness.dataset import FIELD_NAMES

_GATES_VERSION = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$",
        max_length=64,
    ),
]
_RATE = Annotated[float, Field(ge=0.0, le=1.0)]


class _FrozenModel(BaseModel):
    """拒绝未知键并冻结实例。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


class MinimumRateGate(_FrozenModel):
    """指标下限：实测值必须大于等于该比例。"""

    min_rate: _RATE


class MaximumRateGate(_FrozenModel):
    """指标上限：实测值必须小于等于该比例。"""

    max_rate: _RATE


class EvaluationGates(_FrozenModel):
    """一份完整的门槛配置。

    ``field_accuracy_per_field`` 只对显式配置的字段设门槛；未配置的字段仍会
    在报告中给出分子/分母，但不参与 pass/fail 判定。
    """

    gates_version: _GATES_VERSION
    schema_valid_rate: MinimumRateGate
    field_accuracy_overall: MinimumRateGate
    field_accuracy_per_field: dict[str, MinimumRateGate] = Field(default_factory=dict)
    qualification_agreement: MinimumRateGate
    needs_review_recall: MinimumRateGate
    false_qualified_rate: MaximumRateGate

    @model_validator(mode="after")
    def _validate_per_field_keys(self) -> Self:
        unknown = sorted(set(self.field_accuracy_per_field) - set(FIELD_NAMES))
        if unknown:
            raise ValueError(f"unknown per-field gate keys: {', '.join(unknown)}")
        return self


class GatesLoadError(ValueError):
    """门槛配置文件无法读取或不符合格式。"""


def load_gates(path: Path) -> EvaluationGates:
    """从 JSON 文件加载并严格校验门槛配置。"""
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise GatesLoadError(f"无法读取门槛配置 {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise GatesLoadError(f"门槛配置不是合法 JSON {path}: {exc}") from exc

    try:
        return EvaluationGates.model_validate(raw)
    except ValidationError as exc:
        raise GatesLoadError(f"门槛配置校验失败 {path}: {exc}") from exc
