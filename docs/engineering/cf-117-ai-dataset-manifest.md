# CF-117 — AI 数据集清单与正式验收指标口径

- **Status:** Implemented (CF-117)
- **Scope:** `evals/harness/`（资产审计层）、`evals/datasets/`、`evals/metrics/`
- **Related:** [CF-055 评测框架](cf-055-ai-evaluation.md)、[CF-056 红队套件](cf-056-prompt-injection-redteam.md)、
  issue [#70](https://github.com/gg320324492-lgtm/clientflow/issues/70)
- **Migration:** 无。本卡只增加文件资产与只读校验，不新增表、不改变运行时行为。

## 目标

CF-055 让评测「能跑」；CF-117 让数据集与验收指标成为**可审计、可版本化、
有正式口径**的资产：

1. 每份数据集有独立资产清单，声明 ID、版本、样本数、用途、覆盖范围、
   来源与内容摘要；
2. 每个验收指标有机器可读的正式定义（含义、分子、分母、分母为 0 的处理、
   验收阈值与依据）；
3. 校验入口能证明「清单声明的指标集合」与「运行器实际计算的指标集合」
   完全一致；
4. 验收门槛只能引用清单中的指标，且阈值不得偏离正式口径。

只使用合成数据与确定性 mock 通路，不调用真实 AI、不使用真实客户数据。

## 目录

```
evals/
  harness/
    manifest.py   资产清单模型、覆盖范围派生与对照校验
    catalog.py    指标口径目录、指标集合一致性与门槛绑定校验
    verify.py     资产一致性校验命令行入口
  datasets/
    cf055-smoke-v1/
      dataset.json         数据集本体（CF-055 格式）
      asset-manifest.json  本卡新增的资产清单
  metrics/
    cf117-metric-catalog-v1.json  指标口径目录
```

资产清单与数据集分开存放是刻意的：SHA-256 摘要不能写进被摘要的文件自身。
数据结构变更则通过 `manifest_version` / `catalog_version` 升级。

## 资产清单字段

`asset-manifest.json` 使用 `cf117_dataset_manifest.v1`，字段如下：

| 字段 | 含义 | 校验方式 |
| --- | --- | --- |
| `dataset_id` | 数据集稳定 ID | 唯一标识，供门槛与报告引用 |
| `dataset_version` | 数据集版本 | 必须等于 `dataset.json` 的 `manifest.dataset_version` |
| `sample_count` | 样本数 | 必须等于实际样本条数 |
| `purpose` | 用途（如 `release_gate`） | 必须与数据集 manifest 一致 |
| `coverage.fields` | 覆盖的抽取字段 | 必须等于实际样本中显式标注字段的并集 |
| `coverage.qualification_outcomes` | 覆盖的判定结论 | 必须等于实际期望结论的并集 |
| `data_origin` | 来源声明 | 只允许 `synthetic`，模型层直接拒绝其他值 |
| `created_at` | 创建时间 | 与数据集 manifest 一致 |
| `digest_sha256` | 数据集内容摘要 | 必须等于 `EvaluationDataset.digest_sha256()` |
| `dataset_path` | 数据集相对路径 | 供人工与工具定位 |

摘要基于数据集规范化 JSON（键排序、紧凑分隔符、UTF-8），因此缩进或字段
顺序变化不会造成误报；内容变化一定会改变摘要。

## 指标口径目录

`evals/metrics/cf117-metric-catalog-v1.json` 使用 `cf117_metric_catalog.v1`。
每个指标是一个结构化对象：

| 字段 | 含义 |
| --- | --- |
| `metric_id` | 稳定 ID；整体指标用报告键名，字段级指标用 `field_accuracy.<field>` |
| `title` | 人类可读名称 |
| `description` | 指标含义 |
| `numerator` | 分子定义（自然语言，必须无歧义） |
| `denominator` | 分母定义（自然语言，必须无歧义） |
| `zero_denominator_policy` | 分母为 0 的处理；当前固定为 `gate_fails` |
| `acceptance.direction` | `minimum` 或 `maximum` |
| `acceptance.threshold` | 正式验收阈值 |
| `acceptance.rationale` | 阈值依据，不允许只给数字 |

目录共 11 个指标：5 个整体指标 + 6 个字段级指标（`contact_name`、
`company`、`intent`、`key_needs`、`budget_signal`、`timeline`）。定义与
CF-055 运行器的计算口径一一对应，本卡不重写任何计算。

## 一致性校验

运行：

```bash
uv run python -m evals.harness.verify \
  --dataset evals/datasets/cf055-smoke-v1/dataset.json \
  --manifest evals/datasets/cf055-smoke-v1/asset-manifest.json \
  --catalog evals/metrics/cf117-metric-catalog-v1.json \
  --gates evals/gates/cf055-gates-v1.json
```

退出码：`0` 全部通过；`1` 资产不一致；`2` 输入无法读取或格式非法。

校验步骤：

1. **清单 vs 数据集**：样本数、SHA-256 摘要、来源、用途、覆盖范围逐项对照。
2. **运行器指标集合**：用固定 mock 通路实际跑一次评测，从报告对象的
   `per_field` 键与整体指标键收集指标 ID。
3. **目录 vs 运行器**：双向比较。
   - `目录漏列指标`：运行器算了、目录没声明；
   - `运行器未计算目录指标`：目录声明了、运行器没算。
   任一方向有差集即失败，避免只校验单方向造成的恒真。
4. **门槛绑定**：门槛配置引用的指标 ID 必须在目录中声明；已启用的门槛
   方向与阈值必须等于目录中的正式口径（允许只启用指标子集，但不允许
   通过改门槛悄悄放宽验收）。

## 为什么校验不是恒真

测试 `backend/leads/tests/test_eval_assets.py` 故意构造以下错误资产，并
断言校验会失败：

- 清单样本数改大；
- 清单摘要改成全零；
- 来源改成非 `synthetic`；
- 覆盖范围少列一个字段；
- 目录删掉一个运行器会计算的指标（漏列）；
- 目录新增一个运行器不会计算的指标（虚报）；
- 门槛引用目录未声明的指标；
- 门槛把 `schema_valid_rate` 阈值私自放宽到 0.5。

同时，仓库内真实资产必须通过全部校验，运行器实际指标集合必须等于
`expected_catalog_metric_ids()`（5 个整体 + 6 个字段级）。

## 不引入的东西

- 不调用真实 AI / 供应商，全部走 `MockAiGateway`。
- 不使用真实客户数据；清单来源字段只接受 `synthetic`。
- 不引入 Redis / Celery / Dramatiq / Arq。
- 不新增表、不新增迁移。
