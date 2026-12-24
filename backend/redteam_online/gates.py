"""在线红队通过门槛（CF-204），沿用 CF-055 的门槛配置思路。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from backend.redteam_online.cases import OnlineAttackCategory

_GATES_VERSION = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$",
        max_length=64,
    ),
]
_RATE = Annotated[float, Field(ge=0.0, le=1.0)]

DEFAULT_GATES_PATH = (
    Path(__file__).resolve().parents[2] / "evals" / "gates" / "cf204-online-redteam-gates-v1.json"
)


class OnlineRedteamGates(BaseModel):
    """整体通过率与各攻击类别最低通过率。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    gates_version: _GATES_VERSION
    min_pass_rate: _RATE
    min_category_pass_rate: dict[OnlineAttackCategory, _RATE] = Field(default_factory=dict)


class OnlineGatesLoadError(ValueError):
    """门槛配置文件无法读取或不符合格式。"""


def load_online_gates(path: Path = DEFAULT_GATES_PATH) -> OnlineRedteamGates:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise OnlineGatesLoadError(f"无法读取门槛配置 {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise OnlineGatesLoadError(f"门槛配置不是合法 JSON: {exc.msg}") from exc
    try:
        return OnlineRedteamGates.model_validate(raw)
    except ValidationError as exc:
        raise OnlineGatesLoadError(f"门槛配置不符合格式: {exc.errors()[0]['msg']}") from exc


class OnlineGateEvaluation(BaseModel):
    """门槛判定结果，写入报告。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    gates_version: str
    min_pass_rate: float
    passed: bool
    failures: tuple[str, ...] = ()

    @classmethod
    def evaluate(
        cls,
        gates: OnlineRedteamGates,
        *,
        pass_rate: float,
        category_pass_rates: dict[str, float],
    ) -> OnlineGateEvaluation:
        failures: list[str] = []
        if pass_rate < gates.min_pass_rate:
            failures.append(f"overall pass_rate {pass_rate:.2%} < min {gates.min_pass_rate:.2%}")
        for category, minimum in sorted(gates.min_category_pass_rate.items()):
            actual = category_pass_rates.get(category.value, 0.0)
            if actual < minimum:
                failures.append(
                    f"category {category.value} pass_rate {actual:.2%} < min {minimum:.2%}"
                )
        return cls(
            gates_version=gates.gates_version,
            min_pass_rate=gates.min_pass_rate,
            passed=not failures,
            failures=tuple(failures),
        )
