"""CF-117 资产一致性校验入口。

示例::

    uv run python -m evals.harness.verify \\
        --dataset evals/datasets/cf055-smoke-v1/dataset.json \\
        --manifest evals/datasets/cf055-smoke-v1/asset-manifest.json \\
        --catalog evals/metrics/cf055-metric-catalog-v1.json \\
        --gates evals/gates/cf055-gates-v1.json

校验步骤：

1. 资产清单与实际数据集一致（样本数、SHA-256 摘要、来源、覆盖范围）；
2. 运行一次确定性评测，收集运行器实际产出的指标集合；
3. 指标目录与运行器指标集合双向一致；
4. 门槛只引用目录指标，且阈值不偏离正式口径。

退出码：0 表示全部通过，1 表示资产不一致，2 表示输入错误。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from evals.harness.catalog import (
    CatalogLoadError,
    GateBindingError,
    MetricConsistencyError,
    collect_gate_metric_ids,
    collect_runner_metric_ids,
    load_metric_catalog,
    validate_gate_bindings,
    validate_gate_thresholds,
    validate_metric_consistency,
)
from evals.harness.dataset import DatasetLoadError, load_dataset
from evals.harness.gates import GatesLoadError, load_gates
from evals.harness.manifest import (
    ManifestValidationError,
    load_asset_manifest,
    verify_manifest,
)
from evals.harness.runner import EvaluationRunError, run_evaluation


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.harness.verify",
        description="校验数据集资产清单、指标口径目录与验收门槛的一致性。",
    )
    parser.add_argument("--dataset", type=Path, required=True, help="版本化数据集 JSON 路径")
    parser.add_argument("--manifest", type=Path, required=True, help="数据集资产清单 JSON 路径")
    parser.add_argument("--catalog", type=Path, required=True, help="指标口径目录 JSON 路径")
    parser.add_argument("--gates", type=Path, required=True, help="验收门槛配置 JSON 路径")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """执行一次资产一致性校验；返回进程退出码。"""
    args = _build_parser().parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
        manifest = load_asset_manifest(args.manifest)
        catalog = load_metric_catalog(args.catalog)
        gates = load_gates(args.gates)
    except (DatasetLoadError, ManifestValidationError, CatalogLoadError, GatesLoadError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        verify_manifest(manifest, dataset)
        report = asyncio.run(run_evaluation(dataset, gates))
        actual_metric_ids = collect_runner_metric_ids(report.metrics)
        validate_metric_consistency(catalog, actual_metric_ids)
        validate_gate_bindings(catalog, gates)
        validate_gate_thresholds(catalog, gates)
    except (ManifestValidationError, MetricConsistencyError, GateBindingError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except EvaluationRunError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(
        "assets ok:"
        f" dataset_id={manifest.dataset_id}"
        f" dataset_version={manifest.dataset_version}"
        f" samples={manifest.sample_count}"
        f" digest={manifest.digest_sha256}"
        f" metrics={len(actual_metric_ids)}"
        f" gates={len(collect_gate_metric_ids(gates))}"
        f" verdict={report.verdict}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - 入口
    raise SystemExit(main())
