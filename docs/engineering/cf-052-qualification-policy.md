# CF-052 — Deterministic qualification policy

- **Status:** Implemented (CF-052)
- **Scope:** `backend/leads/qualification/policy.py` (L3)
- **Related:** [ADR-107](../adr/ADR-107-ai-gateway.md), [CF-050 gateway](cf-050-ai-gateway.md), [CF-051 extraction](cf-051-lead-extraction.md)
- **Issue:** [#27](https://github.com/gg320324492-lgtm/clientflow/issues/27)
- **Depends on:** CF-050 (`LeadExtractionV1`)

## Purpose

AI 只负责抽取字段，**不决定线索是否可以联系**。本卡在抽取之后、置信度路由
（CF-053）与复核队列（CF-054）之前，用一套声明式、可版本化、可回放的规则把
`LeadExtractionV1` 映射为三态结论：

| 结论 | 含义 |
| --- | --- |
| `qualified` | 规则明确支持进入后续流程 |
| `not_qualified` | 规则明确判定不合格 |
| `needs_review` | 数据不足或规则要求人工确认 |

判定引擎不调用 AI、不访问网络、不读时钟、不写数据库，输入只有「已校验的抽取
结果 + 策略」。

## Data model

`QualificationPolicy` 是一个冻结的 Pydantic 模型，可直接序列化为 JSON 审计与回放：

```text
QualificationPolicy
├── policy_version        qualification_policy.vN
├── description
└── rules[]               QualificationRule
    ├── rule_id           稳定标识，进入判定结果
    ├── description       可读说明
    ├── priority          唯一整数，越大越优先
    ├── condition         声明式条件树
    ├── outcome           condition == matched 时的结论
    └── insufficient_data_outcome
```

条件树由带类型判别字段的冻结模型组成：`always`、`field_present`、
`field_absent`、`field_missing_or_uncertain`、`text_contains_any`、
`key_needs_contain_any`、`overall_confidence_below`、`all_of`、`any_of`、`not`。
未知字段或未知 `kind` 会被 Pydantic 拒绝，因此策略不能携带未声明的行为。

## Why this is deterministic

1. **纯函数**：`evaluate_qualification(extraction, policy=...)` 只依赖两个参数。
   没有 AI 调用、随机数、时钟、环境变量、数据库或全局可变状态。
2. **冻结且可重放**：抽取结果与策略都是冻结模型；策略 JSON 可反序列化回完全
   相同的对象，同一 JSON 永远得到同一结果。
3. **显式全序**：规则按 `priority` 降序求值，优先级在策略构造时强制唯一。
   不存在「后写覆盖前写」，也不存在依赖声明顺序的隐式 tie-break；把规则
   顺序倒过来，判定结果与指纹完全一致。
4. **文本匹配确定**：关键词匹配只使用 `str.casefold()` 子串包含，无正则、
   无 locale、无分词器。
5. **指纹固定**：`input_fingerprint` 是抽取结果规范 JSON 的 SHA-256；
   `decision_fingerprint` 覆盖策略版本、结论、全部命中规则与输入指纹。重复
   运行、进程重启或回放同一策略都会得到相同的指纹。

## Conflict resolution

多条规则可能同时命中。引擎按优先级降序排序，**第一条命中的规则决定结论**，
并把所有命中规则写入 `decision.findings`（含落选的规则）。因此：

- 高优先级 `needs_review` 可以压过 `qualified`，例如低整体置信度；
- 审计记录能看到全部命中原因，而不是只看到最终结论；
- 相同优先级在策略构造时被拒绝，不会出现「谁先声明谁赢」。

## Missing and low-confidence data

三值条件结果把「不满足」与「无法判断」分开：

- `matched`：条件成立；
- `not_matched`：条件明确不成立；
- `insufficient_data`：字段为空、无置信度或低于规则声明的 `min_confidence`。

每条规则必须显式声明 `insufficient_data_outcome`：要么给出结论（通常是
`needs_review`），要么写 `None` 表示忽略。缺失值绝不会被静默当作满足条件。
`field_missing_or_uncertain` 则用于「字段缺失或低置信度本身就触发复核」的规则。

## Rule support is mandatory

每个策略必须**恰好包含一条无条件兜底规则**，且其优先级最低。策略校验在构造时
强制这一点，因此不存在「没有任何规则命中」的路径；每条结论都能追溯到
`deciding_rule_id`，并出现在 `findings` 中。

## Versioning and replay

- 默认策略版本为 `qualification_policy.v1`，注册于 `POLICIES`；
  `resolve_policy(version)` 对未知版本显式报错，不会静默回退。
- 修改阈值或增删规则必须发布新版本字符串；旧版本保留，历史判定可按原策略回放。
- 判定结果本身是冻结、JSON 安全的模型，`as_audit_payload()` 可直接持久化或写日志。

## Storage decision

本卡**不新增数据库表**：判定是纯内存函数，规则与结果都可完整序列化；当前没有
需要跨请求检索的判定记录。持久化判定历史、复核状态与人工覆盖属于 CF-054 的
范围，届时再引入不可变结果表与 Alembic 迁移。抽取结果仍由 CF-051 的
`lead_extraction_result` 保存，本卡不修改其 Schema。

## Test coverage

`backend/leads/tests/test_qualification_policy.py` 覆盖：

- 默认策略每条规则的正例与反例；
- 冲突优先级：低置信度复核压过合格信号，且全部命中规则被记录；
- 缺失字段、低置信度、空 `key_needs` 与无置信度值的显式处理；
- 规则声明顺序不影响结果；
- 重复规则 ID、重复优先级、缺失兜底、兜底非最低优先级、空规则集、未知字段
  均被拒绝；
- 重复运行结果一致、指纹稳定、策略 JSON 往返回放一致；
- 策略版本变化导致同一输入结论不同。
