"""CF-055 评测命令行入口。

示例::

    uv run python -m evals.harness.cli \\
        --dataset evals/datasets/cf055-smoke-v1/dataset.json \\
        --gates evals/gates/cf055-gates-v1.json \\
        --output /tmp/cf055-report.json

退出码：0 表示全部门槛通过，1 表示有未达标项，2 表示输入错误。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from evals.harness.dataset import DatasetLoadError, load_dataset
from evals.harness.gates import GatesLoadError, load_gates
from evals.harness.report import render_text, write_report
from evals.harness.runner import EvaluationRunError, run_evaluation


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.harness.cli",
        description="运行 CF-055 合成数据集评测并生成结构化报告。",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        required=True,
        help="版本化数据集 JSON 路径",
    )
    parser.add_argument(
        "--gates",
        type=Path,
        required=True,
        help="显式门槛配置 JSON 路径",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="结构化报告 JSON 输出路径",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="只写报告文件，不打印人类可读摘要",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """运行一次评测；返回进程退出码。"""
    args = _build_parser().parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
        gates = load_gates(args.gates)
    except (DatasetLoadError, GatesLoadError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        report = asyncio.run(run_evaluation(dataset, gates))
    except EvaluationRunError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    write_report(report, args.output)
    if not args.quiet:
        print(render_text(report))
    return 0 if report.verdict == "pass" else 1


if __name__ == "__main__":  # pragma: no cover - 模块入口
    raise SystemExit(main())
