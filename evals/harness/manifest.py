"""评测数据集资产清单（CF-117）。

CF-055 的 ``dataset.json`` 自带运行期 manifest，但它的用途只是让运行器知道
"这批样本叫什么、针对哪个策略版本"。本模块在其之上增加一份独立的**资产
清单**，把数据集当作可审计、可版本化的资产来管理：

* 清单声明数据集 ID、版本、样本数、用途、覆盖范围、来源与创建时间；
* 清单声明数据集内容的 SHA-256 摘要；
* 清单必须能被校验入口与实际 ``dataset.json`` 对照通过，任何不一致都失败。

清单与数据集分开存放是刻意设计：摘要不能写进被摘要的文件自身。清单只
增加审计层，不改变 CF-055 的数据集格式或运行器语义。

只允许合成来源（``data_origin = "synthetic"``）。非合成来源在模型层直接
拒绝，避免真实客户数据被误纳入评测资产。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from backend.leads.qualification.policy import QualificationOutcome
from evals.harness.dataset import FIELD_NAMES, EvaluationDataset

MANIFEST_FORMAT_VERSION: Final = "cf117_dataset_manifest.v1"
"""资产清单格式版本；不兼容变更必须升级此字符串。"""

_DATASET_ID = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$",
        max_length=64,
    ),
]
_DATASET_VERSION = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$",
        max_length=64,
    ),
]
_TEXT = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]
_RELATIVE_PATH = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"),
]
_DIGEST = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class _FrozenModel(BaseModel):
    """拒绝未知键并冻结实例。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


class CoverageScope(_FrozenModel):
    """数据集覆盖范围：哪些抽取字段与哪些判定结论被显式标注。

    覆盖范围必须与实际样本一致。声明得比实际大，会让人误以为某字段被
    评测过；声明得比实际小，会掩盖实际已覆盖的结论。
    """

    fields: Annotated[tuple[str, ...], Field(min_length=1)]
    qualification_outcomes: Annotated[tuple[QualificationOutcome, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _validate_scope(self) -> Self:
        unknown = sorted(set(self.fields) - set(FIELD_NAMES))
        if unknown:
            raise ValueError(f"unknown covered fields: {', '.join(unknown)}")
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("covered fields must be unique")
        if len(set(self.qualification_outcomes)) != len(self.qualification_outcomes):
            raise ValueError("covered qualification outcomes must be unique")
        return self


class DatasetAssetManifest(_FrozenModel):
    """一份数据集的正式资产清单。

    ``digest_sha256`` 对应 :meth:`EvaluationDataset.digest_sha256`，即对
    数据集规范化 JSON 计算的 SHA-256。运行期间报告也会记录同一摘要，三者
    （清单、数据集、报告）因此可以互相对照。
    """

    manifest_version: Literal["cf117_dataset_manifest.v1"]
    dataset_id: _DATASET_ID
    dataset_version: _DATASET_VERSION
    sample_count: Annotated[int, Field(ge=1)]
    purpose: _TEXT
    coverage: CoverageScope
    data_origin: Literal["synthetic"]
    created_at: AwareDatetime
    digest_sha256: _DIGEST
    dataset_path: _RELATIVE_PATH


class ManifestValidationError(ValueError):
    """资产清单与实际数据集不一致。"""


def load_asset_manifest(path: Path) -> DatasetAssetManifest:
    """从 JSON 文件加载并严格校验一份资产清单。"""
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestValidationError(f"无法读取资产清单 {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestValidationError(f"资产清单不是合法 JSON {path}: {exc}") from exc

    try:
        return DatasetAssetManifest.model_validate(raw)
    except ValidationError as exc:
        raise ManifestValidationError(f"资产清单格式校验失败 {path}: {exc}") from exc


def derive_coverage(dataset: EvaluationDataset) -> CoverageScope:
    """从实际样本派生覆盖范围。"""
    fields = sorted({name for sample in dataset.samples for name in sample.expectations.fields})
    outcomes = sorted(
        {
            sample.expectations.qualification_outcome
            for sample in dataset.samples
            if sample.expectations.qualification_outcome is not None
        },
        key=lambda outcome: outcome.value,
    )
    return CoverageScope(
        fields=tuple(fields),
        qualification_outcomes=tuple(outcomes),
    )


def verify_manifest(
    manifest: DatasetAssetManifest,
    dataset: EvaluationDataset,
) -> None:
    """把资产清单与实际数据集逐项对照；任何不一致都抛出。

    校验项刻意覆盖任务要求的全部口径：样本数、内容摘要、来源声明，以及
    覆盖范围。摘要基于规范化 JSON，所以字段顺序或缩进变化不会造成误报。
    """
    problems: list[str] = []

    if manifest.dataset_version != dataset.manifest.dataset_version:
        problems.append(
            "dataset_version 不一致："
            f"清单 {manifest.dataset_version!r} != 数据集 "
            f"{dataset.manifest.dataset_version!r}"
        )

    if manifest.sample_count != len(dataset.samples):
        problems.append(
            f"sample_count 不一致：清单 {manifest.sample_count} != 实际 {len(dataset.samples)}"
        )

    expected_digest = dataset.digest_sha256()
    if manifest.digest_sha256 != expected_digest:
        problems.append(
            f"digest_sha256 不一致：清单 {manifest.digest_sha256} != 实际 {expected_digest}"
        )

    if manifest.data_origin != dataset.manifest.data_origin:
        problems.append(
            "data_origin 不一致："
            f"清单 {manifest.data_origin!r} != 数据集 {dataset.manifest.data_origin!r}"
        )
    if manifest.data_origin != "synthetic":
        problems.append(f"数据集来源必须是 synthetic，实际为 {manifest.data_origin!r}")

    if manifest.purpose != dataset.manifest.purpose:
        problems.append(
            f"purpose 不一致：清单 {manifest.purpose!r} != 数据集 {dataset.manifest.purpose!r}"
        )

    actual_coverage = derive_coverage(dataset)
    if set(manifest.coverage.fields) != set(actual_coverage.fields):
        problems.append(
            "coverage.fields 不一致："
            f"清单 {sorted(manifest.coverage.fields)} != 实际 {sorted(actual_coverage.fields)}"
        )
    declared_outcomes = {outcome.value for outcome in manifest.coverage.qualification_outcomes}
    actual_outcomes = {outcome.value for outcome in actual_coverage.qualification_outcomes}
    if declared_outcomes != actual_outcomes:
        problems.append(
            "coverage.qualification_outcomes 不一致："
            f"清单 {sorted(declared_outcomes)} != 实际 {sorted(actual_outcomes)}"
        )

    if problems:
        raise ManifestValidationError("资产清单校验失败：" + "；".join(problems))
