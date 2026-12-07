"""CF-055 AI 评测框架。

运行器把固定合成数据集逐条送入 CF-050 mock 网关、CF-051 抽取与
CF-052 判定，再按显式门槛配置生成可复核的结构化报告。
"""

from evals.harness.dataset import (
    DATASET_FORMAT_VERSION,
    DatasetLoadError,
    EvaluationDataset,
    EvaluationSample,
    load_dataset,
)
from evals.harness.gates import EvaluationGates, GatesLoadError, load_gates
from evals.harness.report import EvaluationReport, render_text, write_report
from evals.harness.runner import EVALUATOR_VERSION, EvaluationRunError, run_evaluation

__all__ = [
    "DATASET_FORMAT_VERSION",
    "EVALUATOR_VERSION",
    "DatasetLoadError",
    "EvaluationDataset",
    "EvaluationGates",
    "EvaluationReport",
    "EvaluationRunError",
    "EvaluationSample",
    "GatesLoadError",
    "load_dataset",
    "load_gates",
    "render_text",
    "run_evaluation",
    "write_report",
]
