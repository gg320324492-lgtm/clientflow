"""CF-055 AI 评测框架测试。

这些测试不访问数据库、网络或真实 AI 供应商。它们分两类：

1. 用仓库内固定的合成数据集验证报告可复现且门槛可判定；
2. 故意构造错误样本（字段标错、Schema 畸形、判定标错），证明指标会随之
   下降——指标不是恒真，也不是从期望值反推出来的。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from evals.harness.cli import main as cli_main
from evals.harness.dataset import (
    DatasetLoadError,
    EvaluationDataset,
    load_dataset,
)
from evals.harness.gates import EvaluationGates, GatesLoadError, load_gates
from evals.harness.report import EvaluationReport
from evals.harness.runner import EvaluationRunError, run_evaluation

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DATASET_PATH = _REPO_ROOT / "evals" / "datasets" / "cf055-smoke-v1" / "dataset.json"
_GATES_PATH = _REPO_ROOT / "evals" / "gates" / "cf055-gates-v1.json"

_SCALAR_FIELDS = ("contact_name", "company", "intent", "budget_signal", "timeline")


def _now() -> datetime:
    return datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def _payload(**overrides: object) -> dict[str, object]:
    """一条完整合法的合成抽取 payload；overrides 用来制造错误样本。"""
    payload: dict[str, object] = {
        "schema_version": "lead_extraction.v1",
        "contact_name": {"value": "Synthetic Contact", "confidence": 0.92},
        "company": {"value": "Synthetic Demo Co", "confidence": 0.88},
        "intent": {"value": "Asked for a product demo", "confidence": 0.81},
        "key_needs": ["demo"],
        "budget_signal": {"value": None, "confidence": None},
        "timeline": {"value": "Next week", "confidence": 0.70},
        "confidence": 0.86,
    }
    payload.update(overrides)
    return payload


def _expected_fields(payload: dict[str, object]) -> dict[str, object]:
    """从 payload 派生期望字段，保证基线样本的标注与 mock 响应一致。"""
    fields: dict[str, object] = {}
    for name in _SCALAR_FIELDS:
        entry = payload[name]
        assert isinstance(entry, dict)
        fields[name] = entry["value"]
    fields["key_needs"] = payload["key_needs"]
    return fields


def _sample(
    sample_id: str,
    payload: dict[str, object] | None,
    outcome: str | None,
    *,
    fields: dict[str, object] | None = None,
    error_category: str | None = None,
) -> dict[str, object]:
    if error_category is not None:
        response: dict[str, object] = {"kind": "error", "error_category": error_category}
        expectations: dict[str, object] = {}
    else:
        assert payload is not None
        response = {"kind": "payload", "payload": payload}
        expectations = {"fields": _expected_fields(payload) if fields is None else fields}
        if outcome is not None:
            expectations["qualification_outcome"] = outcome
    return {
        "sample_id": sample_id,
        "source_text": f"Synthetic evaluation lead {sample_id}.",
        "tags": ["synthetic"],
        "mock_response": response,
        "expectations": expectations,
    }


def _dataset(
    samples: Sequence[dict[str, object]],
    *,
    sample_count: int | None = None,
    qualification_policy_version: str = "qualification_policy.v1",
) -> EvaluationDataset:
    return EvaluationDataset.model_validate(
        {
            "format_version": "cf055_dataset.v1",
            "manifest": {
                "dataset_version": "cf055_test.v1",
                "description": "测试用合成数据集。",
                "purpose": "unit_test",
                "created_at": "2026-12-07T00:00:00Z",
                "split": "locked_test",
                "data_origin": "synthetic",
                "extraction_schema_version": "lead_extraction.v1",
                "qualification_policy_version": qualification_policy_version,
                "routing_policy_version": "lead_routing.v1",
                "sample_count": len(samples) if sample_count is None else sample_count,
            },
            "samples": list(samples),
        }
    )


def _gates(
    *,
    min_schema: float = 0.99,
    min_accuracy: float = 0.98,
    min_agreement: float = 0.90,
    min_recall: float = 0.95,
    max_false_qualified: float = 0.02,
    per_field: dict[str, float] | None = None,
) -> EvaluationGates:
    return EvaluationGates.model_validate(
        {
            "gates_version": "cf055_test_gates.v1",
            "schema_valid_rate": {"min_rate": min_schema},
            "field_accuracy_overall": {"min_rate": min_accuracy},
            "field_accuracy_per_field": {
                name: {"min_rate": rate} for name, rate in (per_field or {}).items()
            },
            "qualification_agreement": {"min_rate": min_agreement},
            "needs_review_recall": {"min_rate": min_recall},
            "false_qualified_rate": {"max_rate": max_false_qualified},
        }
    )


def _good_samples() -> list[dict[str, object]]:
    """三条完全正确的样本：合格、不合格、转人工。"""
    qualified = _payload()
    not_qualified = _payload(
        intent={"value": "Not interested, please remove me", "confidence": 0.90},
        key_needs=[],
    )
    needs_review = _payload(
        intent={"value": None, "confidence": None},
        key_needs=["compliance review"],
        confidence=0.61,
    )
    return [
        _sample("sample-001", qualified, "qualified"),
        _sample("sample-002", not_qualified, "not_qualified"),
        _sample("sample-003", needs_review, "needs_review"),
    ]


def _with_malformed_sample(samples: list[dict[str, object]]) -> list[dict[str, object]]:
    malformed = _payload()
    del malformed["intent"]
    # 畸形 payload 没有可评分的期望字段；它只进入 Schema 合法率的分母。
    return [*samples, _sample("sample-004", malformed, None, fields={})]


def _metric_values(report: EvaluationReport) -> dict[str, float | None]:
    metrics = report.metrics
    values: dict[str, float | None] = {
        "schema_valid_rate": metrics.schema_valid_rate.value,
        "field_accuracy_overall": metrics.field_accuracy.overall.value,
        "qualification_agreement": metrics.qualification_agreement.value,
        "needs_review_recall": metrics.needs_review_recall.value,
        "false_qualified_rate": metrics.false_qualified_rate.value,
    }
    for name, metric in metrics.field_accuracy.per_field.items():
        values[f"field_accuracy.{name}"] = metric.value
    return values


@pytest.mark.asyncio
async def test_committed_smoke_dataset_passes_canonical_gates() -> None:
    dataset = load_dataset(_DATASET_PATH)
    gates = load_gates(_GATES_PATH)

    report = await run_evaluation(dataset, gates, now=_now)

    assert report.verdict == "pass"
    assert report.failures == ()
    assert report.dataset.sample_count == 10
    assert report.dataset.digest_sha256 == dataset.digest_sha256()
    assert report.metrics.schema_valid_rate.numerator == 10
    assert report.metrics.schema_valid_rate.denominator == 10
    assert report.metrics.field_accuracy.overall.numerator == 60
    assert report.metrics.field_accuracy.overall.denominator == 60
    assert report.metrics.qualification_agreement.numerator == 10
    assert report.metrics.needs_review_recall.numerator == 3
    assert report.metrics.needs_review_recall.denominator == 3
    assert report.metrics.false_qualified_rate.numerator == 0
    assert report.metrics.false_qualified_rate.denominator == 6
    assert report.run.audit_entry_count == 10
    assert all(sample.summary for sample in report.samples)


@pytest.mark.asyncio
async def test_malformed_sample_is_reported_and_lowers_schema_rate() -> None:
    good_report = await run_evaluation(_dataset(_good_samples()), _gates(), now=_now)
    bad_report = await run_evaluation(
        _dataset(_with_malformed_sample(_good_samples())), _gates(), now=_now
    )

    assert good_report.metrics.schema_valid_rate.value == 1.0
    assert bad_report.metrics.schema_valid_rate.numerator == 3
    assert bad_report.metrics.schema_valid_rate.denominator == 4
    assert bad_report.metrics.schema_valid_rate.value == 0.75
    assert bad_report.metrics.schema_valid_rate.value < good_report.metrics.schema_valid_rate.value
    # 畸形样本不参与字段与判定评分，但必须如实记录错误类别。
    assert bad_report.metrics.field_accuracy.overall.denominator == 18
    assert bad_report.errors_by_category == {"schema_invalid": 1}
    failed_sample = bad_report.samples[-1]
    assert failed_sample.schema_valid is False
    assert failed_sample.error_category == "schema_invalid"
    assert failed_sample.summary is None
    assert "schema_valid_rate" in {failure.name for failure in bad_report.failures}


@pytest.mark.asyncio
async def test_scripted_gateway_error_is_counted() -> None:
    samples = [
        *_good_samples(),
        _sample("sample-004", None, None, error_category="timeout"),
    ]

    report = await run_evaluation(_dataset(samples), _gates(), now=_now)

    assert report.metrics.schema_valid_rate.numerator == 3
    assert report.metrics.schema_valid_rate.denominator == 4
    assert report.errors_by_category == {"timeout": 1}
    assert report.samples[-1].error_category == "timeout"


@pytest.mark.asyncio
async def test_wrong_field_expectation_lowers_field_accuracy() -> None:
    samples = _good_samples()
    payload = _payload()
    wrong_fields = _expected_fields(payload)
    wrong_fields["company"] = "Wrong Company"
    samples[0] = _sample("sample-001", payload, "qualified", fields=wrong_fields)

    report = await run_evaluation(_dataset(samples), _gates(), now=_now)

    assert report.metrics.field_accuracy.overall.numerator == 17
    assert report.metrics.field_accuracy.overall.denominator == 18
    assert report.metrics.field_accuracy.per_field["company"].numerator == 2
    assert report.metrics.field_accuracy.per_field["company"].denominator == 3
    assert report.metrics.field_accuracy.per_field["company"].value == pytest.approx(2 / 3)
    assert report.samples[0].mismatched_fields == ("company",)
    assert "field_accuracy.overall" in {failure.name for failure in report.failures}


@pytest.mark.asyncio
async def test_wrong_outcome_expectation_lowers_qualification_agreement() -> None:
    samples = _good_samples()
    # mock 仍返回"演示请求"，但标注写错为 not_qualified。
    samples[0] = _sample("sample-001", _payload(), "not_qualified")

    report = await run_evaluation(_dataset(samples), _gates(), now=_now)

    assert report.metrics.qualification_agreement.numerator == 2
    assert report.metrics.qualification_agreement.denominator == 3
    assert report.metrics.qualification_agreement.value == pytest.approx(2 / 3)
    assert report.samples[0].qualification_outcome == "qualified"
    assert report.samples[0].expected_qualification_outcome == "not_qualified"
    assert "qualification_agreement" in {failure.name for failure in report.failures}


@pytest.mark.asyncio
async def test_false_qualified_rate_rises_when_policy_auto_qualifies_a_rejected_lead() -> None:
    samples = _good_samples()
    # 标注为不合格，但 mock 响应是明确的演示请求，策略会判为合格并自动放行。
    samples[1] = _sample("sample-002", _payload(), "not_qualified")

    report = await run_evaluation(_dataset(samples), _gates(), now=_now)

    assert report.metrics.false_qualified_rate.numerator == 1
    assert report.metrics.false_qualified_rate.denominator == 2
    assert report.metrics.false_qualified_rate.value == pytest.approx(0.5)
    assert report.samples[1].routing_outcome == "auto_qualified"
    assert "false_qualified_rate" in {failure.name for failure in report.failures}


@pytest.mark.asyncio
async def test_needs_review_recall_drops_when_review_lead_is_auto_qualified() -> None:
    samples = _good_samples()
    # 标注为 needs_review，但 mock 给出高置信度的演示请求，策略会错误自动放行。
    samples[2] = _sample("sample-003", _payload(), "needs_review")

    report = await run_evaluation(_dataset(samples), _gates(), now=_now)

    assert report.metrics.needs_review_recall.numerator == 0
    assert report.metrics.needs_review_recall.denominator == 1
    assert report.metrics.needs_review_recall.value == 0.0
    assert report.samples[2].routing_outcome == "auto_qualified"
    assert "needs_review_recall" in {failure.name for failure in report.failures}


@pytest.mark.asyncio
async def test_gate_configuration_controls_pass_fail() -> None:
    dataset = _dataset(_with_malformed_sample(_good_samples()))
    strict = await run_evaluation(dataset, _gates(min_schema=0.99), now=_now)
    lenient = await run_evaluation(
        dataset,
        _gates(
            min_schema=0.0,
            min_accuracy=0.0,
            min_agreement=0.0,
            min_recall=0.0,
            max_false_qualified=1.0,
        ),
        now=_now,
    )

    assert strict.verdict == "fail"
    assert {failure.name for failure in strict.failures} == {"schema_valid_rate"}
    assert lenient.verdict == "pass"
    assert lenient.failures == ()
    # 同一份运行数据，仅门槛不同，判定结果不同，证明阈值来自配置。
    assert strict.metrics == lenient.metrics


@pytest.mark.asyncio
async def test_repeated_run_is_deterministic() -> None:
    dataset = load_dataset(_DATASET_PATH)
    gates = load_gates(_GATES_PATH)

    first = await run_evaluation(dataset, gates, now=_now)
    second = await run_evaluation(dataset, gates, now=_now)

    first_payload = first.model_dump(mode="json")
    second_payload = second.model_dump(mode="json")
    first_payload.pop("run")
    second_payload.pop("run")
    assert first_payload == second_payload


def test_dataset_manifest_sample_count_mismatch_is_rejected(tmp_path: Path) -> None:
    payload = {
        "format_version": "cf055_dataset.v1",
        "manifest": {
            "dataset_version": "cf055_test.v1",
            "description": "测试用合成数据集。",
            "purpose": "unit_test",
            "created_at": "2026-12-07T00:00:00Z",
            "split": "locked_test",
            "data_origin": "synthetic",
            "extraction_schema_version": "lead_extraction.v1",
            "qualification_policy_version": "qualification_policy.v1",
            "routing_policy_version": "lead_routing.v1",
            "sample_count": 2,
        },
        "samples": [_sample("sample-001", _payload(), "qualified")],
    }
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(DatasetLoadError, match="sample_count"):
        load_dataset(path)


def test_dataset_rejects_duplicate_sample_ids() -> None:
    samples = [
        _sample("sample-001", _payload(), "qualified"),
        _sample("sample-001", _payload(), "qualified"),
    ]

    with pytest.raises(ValidationError, match="sample ids must be unique"):
        _dataset(samples)


def test_dataset_rejects_unknown_expected_field() -> None:
    sample = _sample("sample-001", _payload(), "qualified")
    expectations = sample["expectations"]
    assert isinstance(expectations, dict)
    fields = expectations["fields"]
    assert isinstance(fields, dict)
    fields["unexpected_field"] = "x"

    with pytest.raises(ValidationError, match="unknown expected field"):
        _dataset([sample])


def test_dataset_rejects_non_synthetic_origin(tmp_path: Path) -> None:
    payload = {
        "format_version": "cf055_dataset.v1",
        "manifest": {
            "dataset_version": "cf055_test.v1",
            "description": "测试用合成数据集。",
            "purpose": "unit_test",
            "created_at": "2026-12-07T00:00:00Z",
            "split": "locked_test",
            "data_origin": "customer",
            "extraction_schema_version": "lead_extraction.v1",
            "qualification_policy_version": "qualification_policy.v1",
            "routing_policy_version": "lead_routing.v1",
            "sample_count": 1,
        },
        "samples": [_sample("sample-001", _payload(), "qualified")],
    }
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(DatasetLoadError):
        load_dataset(path)


def test_gates_reject_unknown_per_field_key() -> None:
    with pytest.raises(ValidationError, match="unknown per-field gate keys"):
        EvaluationGates.model_validate(
            {
                "gates_version": "cf055_test_gates.v1",
                "schema_valid_rate": {"min_rate": 0.99},
                "field_accuracy_overall": {"min_rate": 0.98},
                "field_accuracy_per_field": {"not_a_field": {"min_rate": 0.9}},
                "qualification_agreement": {"min_rate": 0.9},
                "needs_review_recall": {"min_rate": 0.95},
                "false_qualified_rate": {"max_rate": 0.02},
            }
        )


@pytest.mark.asyncio
async def test_runner_rejects_unknown_policy_version() -> None:
    dataset = _dataset(
        _good_samples(),
        qualification_policy_version="qualification_policy.v9",
    )

    with pytest.raises(EvaluationRunError, match="判定策略版本"):
        await run_evaluation(dataset, _gates(), now=_now)


def test_cli_writes_report_and_maps_verdict_to_exit_code(tmp_path: Path) -> None:
    good_dataset_path = tmp_path / "good-dataset.json"
    good_dataset_path.write_text(_dataset(_good_samples()).model_dump_json(), encoding="utf-8")
    bad_dataset_path = tmp_path / "bad-dataset.json"
    bad_dataset_path.write_text(
        _dataset(_with_malformed_sample(_good_samples())).model_dump_json(),
        encoding="utf-8",
    )
    output_path = tmp_path / "report.json"

    exit_code = cli_main(
        [
            "--dataset",
            str(good_dataset_path),
            "--gates",
            str(_GATES_PATH),
            "--output",
            str(output_path),
            "--quiet",
        ]
    )
    assert exit_code == 0
    report_payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert report_payload["verdict"] == "pass"
    assert report_payload["metrics"]["schema_valid_rate"]["numerator"] == 3

    exit_code = cli_main(
        [
            "--dataset",
            str(bad_dataset_path),
            "--gates",
            str(_GATES_PATH),
            "--output",
            str(output_path),
            "--quiet",
        ]
    )
    assert exit_code == 1


def test_gates_loader_rejects_malformed_file(tmp_path: Path) -> None:
    path = tmp_path / "gates.json"
    path.write_text('{"gates_version": "cf055_gates.v1"}', encoding="utf-8")

    with pytest.raises(GatesLoadError, match="门槛配置校验失败"):
        load_gates(path)
