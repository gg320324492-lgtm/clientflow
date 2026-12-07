# CF-055 AI 评测框架

## 目标

用固定合成数据集度量 M5 的抽取与判定质量，为「是否达到上线门槛」提供
可重复、可审计的证据。评测只走 mock 网关与确定性策略，不调用真实 AI、
不使用真实客户数据，也不引入评测 SaaS。

## 目录

```
evals/
  harness/
    dataset.py   数据集格式、加载与摘要
    gates.py     显式验收门槛配置
    runner.py    mock 网关 → CF-051 抽取 → CF-052 判定 → CF-053 路由
    report.py    结构化报告、门槛判定与人类可读摘要
    cli.py       命令行入口
  datasets/
    cf055-smoke-v1/dataset.json   固定合成数据集
  gates/
    cf055-gates-v1.json           验收门槛
```

报告是运行时产物，不提交到仓库；`evals/reports/` 被 `.gitignore` 忽略。

## 数据集格式

数据集是单个 JSON 文件，顶层带 `format_version`，当前为
`cf055_dataset.v1`。`manifest` 记录版本、样本数、创建时间、用途、数据来源
（只允许 `synthetic`）、split，以及所针对的抽取 Schema、判定策略与路由策略
版本。每条样本包含：

| 字段 | 含义 |
| --- | --- |
| `sample_id` | 数据集内唯一、稳定的样本 id |
| `source_text` | 合成线索文本，按真实调用路径送入网关 |
| `tags` | 可选的分类标签，便于分层查看 |
| `mock_response` | `kind=payload` 时给固定 payload（可合法也可畸形）；`kind=error` 时给固定错误类别 |
| `expectations.fields` | 期望抽取字段；只对显式列出的字段评分，`null` 表示期望缺失 |
| `expectations.qualification_outcome` | 期望判定结论；省略则只参与 Schema 指标 |

加载器严格拒绝未知键、重复 `sample_id`、manifest 样本数与实际条数不一致、
非法字段名，以及任何非 `synthetic` 来源。

## 指标定义

所有指标都由本次运行的逐样本结果累计，报告同时给出分子与分母。字段文本
比较前会折叠空白并忽略大小写；`key_needs` 按集合比较（顺序与重复无关）。
置信度不参与字段准确率。

| 指标 | 分子 | 分母 |
| --- | --- | --- |
| Schema 合法率 `schema_valid_rate` | 网关返回且通过 Schema 校验的样本数 | 全部样本数 |
| 字段准确率 `field_accuracy` | 匹配的「样本 × 已标注字段」数 | 全部可评分的「样本 × 已标注字段」数（仅 Schema 合法样本） |
| 判定一致率 `qualification_agreement` | CF-052 结论与期望一致的样本数 | Schema 合法且有期望结论的样本数 |
| 复核召回率 `needs_review_recall` | 期望 `needs_review` 且 CF-053 路由为 `needs_review` 的样本数 | Schema 合法且期望 `needs_review` 的样本数 |
| 误判合格率 `false_qualified_rate` | 期望非 `qualified` 但 CF-053 路由为 `auto_qualified` 的样本数 | Schema 合法且期望非 `qualified` 的样本数 |

网关错误（超时、限流、不可用、永久失败、Schema 不合法）不参与字段与判定
评分，但会进入 Schema 合法率分母，并在报告中按错误类别计数。这样"调用失败"
不会被静默地从质量证据中排除。

## 门槛判定

门槛完全来自 `evals/gates/*.json`，运行器不内置疑值：

```json
{
  "gates_version": "cf055_gates.v1",
  "schema_valid_rate": {"min_rate": 0.99},
  "field_accuracy_overall": {"min_rate": 0.98},
  "field_accuracy_per_field": {"contact_name": {"min_rate": 0.98}},
  "qualification_agreement": {"min_rate": 0.90},
  "needs_review_recall": {"min_rate": 0.95},
  "false_qualified_rate": {"max_rate": 0.02}
}
```

- 下限门槛：实测值必须 `>= min_rate`；
- 上限门槛：实测值必须 `<= max_rate`；
- 分母为 0 视为未通过：没有证据不能放行；
- `field_accuracy_per_field` 只判定显式配置的字段；
- 报告记录 `gates_version`，并列出全部 `failures`。

## 报告与可复现性

结构化报告（JSON）包含：

- 数据集摘要与内容 SHA-256（`digest_sha256`），证明输入未被替换；
- 抽取 Schema、判定策略、路由策略、门槛版本；
- mock 供应商、模型与提示词版本常量；
- 开始/结束时间、运行耗时、审计条目数、网关延迟总计与 token 总数；
- 五项指标的分子/分母/比例，以及逐样本的 `matched_fields` /
  `mismatched_fields`、判定与路由结果；
- 全部门槛结果、未达标项清单与 `pass` / `fail` 结论。

每条样本的 `request_id` 由 `uuid5(固定命名空间, 数据集版本 + sample_id)`
派生；mock 网关逐样本固定响应。因此相同数据集、策略与门槛会得到相同指标，
只有时间与延迟字段变化。人类可读摘要由同一份报告渲染，数字不会与 JSON
分歧。

## 运行方式

```bash
uv run python -m evals.harness.cli \
  --dataset evals/datasets/cf055-smoke-v1/dataset.json \
  --gates evals/gates/cf055-gates-v1.json \
  --output /tmp/cf055-report.json
```

退出码：`0` 全部门槛通过，`1` 有未达标项，`2` 输入或配置错误。

## 如何证明指标不是恒真

`backend/leads/tests/test_ai_evaluation.py` 覆盖以下反例：

- 把一条 Schema 合法样本改成缺字段 payload → `schema_valid_rate` 从 1.0
  降到 0.75，并记录 `schema_invalid`；
- 把字段标注故意写错 → 总体字段准确率与对应字段准确率下降，样本报告列出
  `mismatched_fields`；
- 把判定标注写错 → 判定一致率下降；
- 让期望不合格的样本被策略自动判为合格 → 误判合格率从 0 上升，门槛失败；
- 让期望复核的样本被自动放行 → 复核召回率下降，门槛失败；
- 同一运行数据只更换门槛配置 → `pass` / `fail` 结论变化，证明阈值来自配置；
- 固定数据集重复运行 → 除运行时间外报告完全一致。

另外，仓库内的 `cf055-smoke.v1` 固定数据集会被测试实际运行，并断言
`10/10` Schema 合法、`60/60` 字段匹配、`10/10` 判定一致、`3/3` 复核召回、
`0/6` 误判合格。这些数字来自运行结果，不是常量注入。

## 无新增表

评测是纯文件与内存实现：数据集从 JSON 读取，运行过程使用
`InMemoryAiAuditLog`，报告写回文件。评测结果不参与生产读写，也不要求租户
隔离或跨进程共享，因此不新增数据库表，也不需要 Alembic 迁移。

## 不在本卡范围

- 红队 / 提示注入用例由 CF-056 负责；
- 不调用真实模型，不评估真实供应商成本；
- 不写前端；
- mock 响应固定，指标度量的是「抽取/判定/路由流水线 + 标注一致度」，
  不是模型本身的泛化能力。接入真实网关时只需替换 `MockAiGateway` 适配器，
  数据集、指标与报告格式保持不变。
