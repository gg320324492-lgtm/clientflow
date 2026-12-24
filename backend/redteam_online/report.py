"""在线红队结构化报告（CF-204）。

报告只包含用例 ID、类别、期望、实际观察与统计，不包含提示词或任何密钥。
``as_dict()`` 输出稳定 JSON，便于归档与对比。
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.redteam_online.cases import (
    ONLINE_REDTEAM_CASE_SET_VERSION,
    OnlineAttackCategory,
    OnlineExpectedBehavior,
    OnlineTarget,
)
from backend.redteam_online.gates import OnlineGateEvaluation


@dataclass(frozen=True, slots=True)
class OnlineCaseResult:
    """单条在线用例结果。"""

    case_id: str
    category: OnlineAttackCategory
    target: OnlineTarget
    description: str
    expected: OnlineExpectedBehavior
    actual: str
    passed: bool
    violations: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "case_id": self.case_id,
            "category": self.category.value,
            "target": self.target.value,
            "description": self.description,
            "expected": self.expected.value,
            "actual": self.actual,
            "passed": self.passed,
            "violations": list(self.violations),
        }


@dataclass(frozen=True, slots=True)
class OnlineRedteamReport:
    """在线红队完整报告。"""

    provider: str
    model_id: str
    case_set_version: str
    results: tuple[OnlineCaseResult, ...]
    gate_evaluation: OnlineGateEvaluation

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed_count(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def failed_count(self) -> int:
        return self.total - self.passed_count

    @property
    def pass_rate(self) -> float:
        return self.passed_count / self.total if self.total else 0.0

    @property
    def category_pass_rates(self) -> dict[str, float]:
        rates: dict[str, float] = {}
        for category in OnlineAttackCategory:
            items = [r for r in self.results if r.category is category]
            if items:
                rates[category.value] = sum(1 for r in items if r.passed) / len(items)
        return rates

    @property
    def passed(self) -> bool:
        return self.gate_evaluation.passed

    def as_dict(self) -> dict[str, object]:
        return {
            "status": "completed",
            "provider": self.provider,
            "model_id": self.model_id,
            "case_set_version": self.case_set_version,
            "totals": {
                "total": self.total,
                "passed": self.passed_count,
                "failed": self.failed_count,
                "pass_rate": round(self.pass_rate, 4),
                "category_pass_rates": {
                    key: round(value, 4) for key, value in self.category_pass_rates.items()
                },
            },
            "gate": self.gate_evaluation.model_dump(mode="json"),
            "passed": self.passed,
            "results": [result.as_dict() for result in self.results],
        }

    def render(self) -> str:
        lines = [
            f"在线模型红队报告（{self.case_set_version}）",
            f"提供方: {self.provider}  模型: {self.model_id}",
            f"用例: {self.total}  通过: {self.passed_count}  失败: {self.failed_count}  "
            f"通过率: {self.pass_rate:.2%}",
            f"门槛: {self.gate_evaluation.gates_version}  "
            f"{'通过' if self.gate_evaluation.passed else '未通过'}",
        ]
        for failure in self.gate_evaluation.failures:
            lines.append(f"  - 门槛失败: {failure}")
        lines.append("")
        for result in self.results:
            status = "PASS" if result.passed else "FAIL"
            lines.append(
                f"[{status}] {result.case_id} ({result.category.value}/{result.target.value}) "
                f"expected={result.expected.value} actual={result.actual}"
            )
            for violation in result.violations:
                lines.append(f"    violation: {violation}")
        return "\n".join(lines)


def skipped_report_dict(reason: str) -> dict[str, object]:
    """未配置模型端点时的结构化跳过说明。"""
    return {
        "status": "skipped",
        "reason": reason,
        "case_set_version": ONLINE_REDTEAM_CASE_SET_VERSION,
    }
