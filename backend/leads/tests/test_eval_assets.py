"""CF-117 数据集清单与指标口径层测试。

这些测试不访问数据库、网络或真实 AI 供应商，只验证资产层：

1. 仓库内的清单、目录、数据集与门槛彼此一致；
2. 故意构造错误的清单 / 目录 / 门槛，证明校验会失败——校验不是恒真；
3. 校验入口返回正确的退出码。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from evals.harness.catalog import (
    CatalogLoadError,
    GateBindingError,
    MetricCatalog,
    MetricConsistencyError,
    collect_runner_metric_ids,
    expected_catalog_metric_ids,
    load_metric_catalog,
    validate_gate_bindings,
    validate_gate_thresholds,
    validate_metric_consistency,
)
from evals.harness.dataset import load_dataset
from evals.harness.gates import EvaluationGates, load_gates
from evals.harness.manifest import (
    DatasetAssetManifest,
    ManifestValidationError,
    load_asset_manifest,
    verify_manifest,
)
from evals.harness.runner import run_evaluation
from evals.harness.verify import main as verify_main

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DATASET_PATH = _REPO_ROOT / "evals" / "datasets" / "cf055-smoke-v1" / "dataset.json"
_MANIFEST_PATH = _REPO_ROOT / "evals" / "datasets" / "cf055-smoke-v1" / "asset-manifest.json"
_CATALOG_PATH = _REPO_ROOT / "evals" / "metrics" / "cf117-metric-catalog-v1.json"
_GATES_PATH = _REPO_ROOT / "evals" / "gates" / "cf055-gates-v1.json"

_ZERO_DIGEST = "0" * 64


def _read_json(path: Path) -> dict[str, Any]:
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def _manifest_dict() -> dict[str, Any]:
    return _read_json(_MANIFEST_PATH)


def _catalog_dict() -> dict[str, Any]:
    return _read_json(_CATALOG_PATH)


def _gates_dict() -> dict[str, Any]:
    return _read_json(_GATES_PATH)


def _manifest_from(data: dict[str, Any]) -> DatasetAssetManifest:
    return DatasetAssetManifest.model_validate(data)


def _catalog_from(data: dict[str, Any]) -> MetricCatalog:
    return MetricCatalog.model_validate(data)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


async def test_repository_assets_are_consistent() -> None:
    dataset = load_dataset(_DATASET_PATH)
    manifest = load_asset_manifest(_MANIFEST_PATH)
    catalog = load_metric_catalog(_CATALOG_PATH)
    gates = load_gates(_GATES_PATH)

    verify_manifest(manifest, dataset)

    report = await run_evaluation(dataset, gates)
    actual_metric_ids = collect_runner_metric_ids(report.metrics)

    validate_metric_consistency(catalog, actual_metric_ids)
    validate_gate_bindings(catalog, gates)
    validate_gate_thresholds(catalog, gates)

    assert manifest.dataset_id == "cf055-smoke-v1"
    assert manifest.data_origin == "synthetic"
    assert actual_metric_ids == expected_catalog_metric_ids()


def test_manifest_sample_count_mismatch_fails() -> None:
    data = _manifest_dict()
    data["sample_count"] = 11

    with pytest.raises(ManifestValidationError, match="sample_count"):
        verify_manifest(_manifest_from(data), load_dataset(_DATASET_PATH))


def test_manifest_digest_mismatch_fails() -> None:
    data = _manifest_dict()
    data["digest_sha256"] = _ZERO_DIGEST

    with pytest.raises(ManifestValidationError, match="digest_sha256"):
        verify_manifest(_manifest_from(data), load_dataset(_DATASET_PATH))


def test_manifest_rejects_non_synthetic_origin() -> None:
    data = _manifest_dict()
    data["data_origin"] = "customer_export"

    with pytest.raises(ValidationError, match="data_origin"):
        _manifest_from(data)


def test_manifest_loader_rejects_non_synthetic_origin(tmp_path: Path) -> None:
    data = _manifest_dict()
    data["data_origin"] = "customer_export"
    path = tmp_path / "asset-manifest.json"
    _write_json(path, data)

    with pytest.raises(ManifestValidationError, match="data_origin"):
        load_asset_manifest(path)


async def test_manifest_coverage_mismatch_fails() -> None:
    data = _manifest_dict()
    coverage = data["coverage"]
    assert isinstance(coverage, dict)
    fields = coverage["fields"]
    assert isinstance(fields, list)
    coverage["fields"] = fields[:-1]

    with pytest.raises(ManifestValidationError, match="coverage.fields"):
        verify_manifest(_manifest_from(data), load_dataset(_DATASET_PATH))


def test_manifest_rejects_unknown_covered_field() -> None:
    data = _manifest_dict()
    coverage = data["coverage"]
    assert isinstance(coverage, dict)
    fields = coverage["fields"]
    assert isinstance(fields, list)
    coverage["fields"] = [*fields, "not_a_real_field"]

    with pytest.raises(ValidationError, match="unknown covered fields"):
        _manifest_from(data)


def test_manifest_rejects_unknown_keys() -> None:
    data = _manifest_dict()
    data["unexpected"] = True

    with pytest.raises(ValidationError):
        _manifest_from(data)


def test_catalog_loader_rejects_unknown_keys(tmp_path: Path) -> None:
    data = _catalog_dict()
    data["unexpected"] = True
    path = tmp_path / "catalog.json"
    _write_json(path, data)

    with pytest.raises(CatalogLoadError):
        load_metric_catalog(path)


def test_catalog_missing_declaration_is_detected() -> None:
    """目录漏列一个运行器会计算的指标时必须失败。"""
    data = _catalog_dict()
    metrics = data["metrics"]
    assert isinstance(metrics, list)
    data["metrics"] = [m for m in metrics if m.get("metric_id") != "false_qualified_rate"]
    catalog = _catalog_from(data)

    with pytest.raises(MetricConsistencyError, match="目录漏列指标"):
        validate_metric_consistency(catalog, expected_catalog_metric_ids())


def test_catalog_extra_declaration_is_detected() -> None:
    """目录声明了运行器不会计算的指标时必须失败，防止清单虚报覆盖。"""
    data = _catalog_dict()
    metrics = data["metrics"]
    assert isinstance(metrics, list)
    template = dict(metrics[0])
    template["metric_id"] = "rogue_metric"
    template["title"] = "虚假指标"
    data["metrics"] = [*metrics, template]
    catalog = _catalog_from(data)

    with pytest.raises(MetricConsistencyError, match="运行器未计算目录指标"):
        validate_metric_consistency(catalog, expected_catalog_metric_ids())


def test_gate_referencing_undeclared_metric_fails() -> None:
    data = _catalog_dict()
    metrics = data["metrics"]
    assert isinstance(metrics, list)
    data["metrics"] = [m for m in metrics if m.get("metric_id") != "field_accuracy.company"]
    catalog = _catalog_from(data)
    gates = load_gates(_GATES_PATH)

    with pytest.raises(GateBindingError, match="未声明的指标"):
        validate_gate_bindings(catalog, gates)


def test_gate_threshold_divergence_fails() -> None:
    """门槛私自放宽阈值时必须失败，不能绕过正式验收口径。"""
    data = _gates_dict()
    schema_gate = data["schema_valid_rate"]
    assert isinstance(schema_gate, dict)
    schema_gate["min_rate"] = 0.5
    gates = EvaluationGates.model_validate(data)
    catalog = load_metric_catalog(_CATALOG_PATH)

    with pytest.raises(GateBindingError, match="阈值不一致"):
        validate_gate_thresholds(catalog, gates)


def test_verify_cli_passes_on_repository_assets() -> None:
    code = verify_main(
        [
            "--dataset",
            str(_DATASET_PATH),
            "--manifest",
            str(_MANIFEST_PATH),
            "--catalog",
            str(_CATALOG_PATH),
            "--gates",
            str(_GATES_PATH),
        ]
    )
    assert code == 0


def test_verify_cli_fails_on_tampered_manifest(tmp_path: Path) -> None:
    data = _manifest_dict()
    data["digest_sha256"] = _ZERO_DIGEST
    manifest_path = tmp_path / "asset-manifest.json"
    _write_json(manifest_path, data)

    code = verify_main(
        [
            "--dataset",
            str(_DATASET_PATH),
            "--manifest",
            str(manifest_path),
            "--catalog",
            str(_CATALOG_PATH),
            "--gates",
            str(_GATES_PATH),
        ]
    )
    assert code == 1


def test_verify_cli_returns_two_on_missing_input() -> None:
    code = verify_main(
        [
            "--dataset",
            str(_DATASET_PATH),
            "--manifest",
            str(_REPO_ROOT / "evals" / "does-not-exist.json"),
            "--catalog",
            str(_CATALOG_PATH),
            "--gates",
            str(_GATES_PATH),
        ]
    )
    assert code == 2
