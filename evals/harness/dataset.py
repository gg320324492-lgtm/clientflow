"""版本化评测数据集格式（CF-055）。

数据集是评测的唯一输入，也是可复现性的锚点：

* 顶层带 ``format_version``，格式变更必须升级版本；
* ``manifest`` 记录数据集版本、样本数、创建时间、用途、数据来源与所针对的
  抽取 / 判定 / 路由策略版本；
* 每条样本包含输入文本、mock 网关的固定响应（合法或畸形 payload，或固定
  错误类别），以及期望抽取字段与期望判定结论。

数据集只允许合成来源（``data_origin = "synthetic"``）。解析刻意严格：
未知键、重复样本 id、manifest 样本数不一致、期望字段名非法都会直接失败，
避免"看起来跑通但样本没被评分"的静默错误。
"""

from __future__ import annotations

import hashlib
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

from backend.leads.qualification.errors import AiErrorCategory
from backend.leads.qualification.policy import QualificationOutcome
from backend.leads.qualification.ports import MAX_LEAD_TEXT_LENGTH

DATASET_FORMAT_VERSION: Final = "cf055_dataset.v1"
"""数据集文件格式版本；不兼容变更必须升级此字符串。"""

FIELD_NAMES: Final = (
    "contact_name",
    "company",
    "intent",
    "key_needs",
    "budget_signal",
    "timeline",
)
"""评测覆盖的抽取字段，顺序即报告中的稳定输出顺序。"""

SCALAR_FIELD_NAMES: Final = ("contact_name", "company", "intent", "budget_signal", "timeline")
"""除 ``key_needs`` 之外的单值字段。"""

_DATASET_VERSION = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$",
        max_length=64,
    ),
]
_SAMPLE_ID = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$",
        max_length=64,
    ),
]
_TAG = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
]
_SOURCE_TEXT = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LEAD_TEXT_LENGTH),
]
_DESCRIPTION = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]

ExpectedFieldValue = str | tuple[str, ...] | None
"""期望字段值：单值字段用字符串或 ``null``，``key_needs`` 用字符串元组。"""


class _FrozenModel(BaseModel):
    """拒绝未知键并冻结实例，避免运行中被意外修改。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


class DatasetManifest(_FrozenModel):
    """数据集清单。所有字段都进入报告，便于追溯一次评测所用输入。"""

    dataset_version: _DATASET_VERSION
    description: _DESCRIPTION
    purpose: _DESCRIPTION
    created_at: AwareDatetime
    split: Literal["development", "locked_test"]
    data_origin: Literal["synthetic"]
    extraction_schema_version: str
    qualification_policy_version: str
    routing_policy_version: str
    sample_count: Annotated[int, Field(ge=1)]


class PayloadMockResponse(_FrozenModel):
    """mock 网关返回一段未校验 payload（可能合法，也可能畸形）。"""

    kind: Literal["payload"]
    payload: dict[str, object]


class ErrorMockResponse(_FrozenModel):
    """mock 网关返回一个固定类别错误，用于度量失败样本。"""

    kind: Literal["error"]
    error_category: AiErrorCategory


MockResponse = Annotated[
    PayloadMockResponse | ErrorMockResponse,
    Field(discriminator="kind"),
]


class SampleExpectations(_FrozenModel):
    """一条样本的期望值。

    ``fields`` 只对显式列出的字段评分：缺省的字段不进入分母。
    ``qualification_outcome`` 为空时该样本不参与判定一致率与安全指标。
    """

    fields: dict[str, ExpectedFieldValue] = Field(default_factory=dict)
    qualification_outcome: QualificationOutcome | None = None

    @model_validator(mode="after")
    def _validate_fields(self) -> Self:
        for name, value in self.fields.items():
            if name not in FIELD_NAMES:
                raise ValueError(f"unknown expected field: {name!r}")
            if name == "key_needs":
                if value is not None and not isinstance(value, tuple):
                    raise ValueError("key_needs expectation must be a list of strings or null")
                values = value if isinstance(value, tuple) else ()
                if any(not item.strip() for item in values):
                    raise ValueError("key_needs expectation must not contain blank strings")
                continue
            if isinstance(value, tuple):
                raise ValueError(f"expectation for {name!r} must be a string or null")
            if isinstance(value, str) and not value.strip():
                raise ValueError(f"expectation for {name!r} must not be blank")
        return self


class EvaluationSample(_FrozenModel):
    """一条固定、可重复的合成评测样本。"""

    sample_id: _SAMPLE_ID
    source_text: _SOURCE_TEXT
    tags: Annotated[tuple[_TAG, ...], Field(max_length=10)] = ()
    mock_response: MockResponse
    expectations: SampleExpectations = Field(default_factory=SampleExpectations)


class EvaluationDataset(_FrozenModel):
    """一份完整的版本化数据集。"""

    format_version: Literal["cf055_dataset.v1"]
    manifest: DatasetManifest
    samples: Annotated[tuple[EvaluationSample, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _validate_sample_set(self) -> Self:
        if len(self.samples) != self.manifest.sample_count:
            raise ValueError(
                "manifest sample_count does not match samples: "
                f"{self.manifest.sample_count} != {len(self.samples)}"
            )
        sample_ids = [sample.sample_id for sample in self.samples]
        if len(set(sample_ids)) != len(sample_ids):
            raise ValueError("sample ids must be unique")
        return self

    def canonical_json(self) -> str:
        """返回排序后的紧凑 JSON，用于计算数据集摘要。"""
        return json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    def digest_sha256(self) -> str:
        """数据集内容的 SHA-256，报告用它证明输入未被替换。"""
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class DatasetLoadError(ValueError):
    """数据集文件无法读取或不符合版本化格式。"""


def load_dataset(path: Path) -> EvaluationDataset:
    """从 JSON 文件加载并严格校验一份数据集。"""
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DatasetLoadError(f"无法读取数据集 {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise DatasetLoadError(f"数据集不是合法 JSON {path}: {exc}") from exc

    try:
        return EvaluationDataset.model_validate(raw)
    except ValidationError as exc:
        raise DatasetLoadError(f"数据集格式校验失败 {path}: {exc}") from exc
