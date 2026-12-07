# CF-051 — Lead extraction and summary

- **Status:** Implemented (CF-051)
- **Scope:** `backend/leads/qualification/` (L3)
- **Related:** [ADR-107](../adr/ADR-107-ai-gateway.md), [CF-050 gateway](cf-050-ai-gateway.md)
- **Issue:** [#26](https://github.com/gg320324492-lgtm/clientflow/issues/26)
- **Depends on:** CF-050 (`AiGateway`, `LeadExtractionV1`, error taxonomy, audit)

## Purpose

在 CF-050 的网关之上，把「一条线索事件 + 一份联系人快照」变成：

1. 经 `AiGatewayPort` 调用、通过 `LeadExtractionV1` 校验的结构化抽取；
2. 一段只由抽取结果派生、有明确长度上限的可读摘要；
3. 一条按版本追加的持久化结果记录；
4. 每次调用一条不含提示词/原文/抽取值的 `AiCallAuditEntry`（由 CF-050 网关写入）。

本卡不实现确定性判定规则（CF-052）、置信度路由（CF-053）或复核队列（CF-054），
也不调用真实 AI、不写 CRM、不存真实客户数据。

## Service flow

`LeadExtractionService.extract(...)`：

1. `compose_extraction_text(event, contact)` 组合带固定标签的抽取文本，
   并裁剪到 `MAX_LEAD_TEXT_LENGTH`；该文本只交给网关，绝不持久化。
2. `AiGateway.extract_lead_fields(...)` 在 deadline 内完成调用、Schema 校验、
   错误分类和单次审计。
3. `build_lead_summary(...)` 仅使用校验后的 `LeadExtractionV1` 值生成摘要。
4. 读取该线索当前最大版本号，追加 `version = N + 1` 的新记录并提交。

租户身份是必填参数，调用方必须从认证会话派生；服务不接受请求体、查询参数或
请求头传入的 `tenant_id`。

## Versioning strategy

`lead_extraction_result` 每次成功抽取追加一行，绝不覆盖历史：

| 列 | 含义 |
| --- | --- |
| `version` | 同一 `(tenant_id, lead_id)` 内单调递增，从 1 开始 |
| `schema_version` | 抽取输出契约版本，例如 `lead_extraction.v1` |
| `prompt_version` | 产生结果时使用的提示词版本 |
| `summary_strategy_version` | 摘要生成策略版本，当前为 `lead_summary.v1` |
| `provider` / `model_id` | 供应商与模型标识（本卡为 mock） |
| `request_id` | 与审计条目关联的调用 ID |
| `extraction` | 校验后的 JSONB 快照 |
| `summary` | 不超过 500 字符的摘要 |
| `latency_ms` / `input_tokens` / `output_tokens` | 调用元数据 |

- `UNIQUE (tenant_id, lead_id, version)`：并发追加若争用同一版本号会显式
  失败（IntegrityError），不会静默覆盖；调用方可重新读取最大版本后追加。
- `(tenant_id, lead_id)` 复合外键指向 `lead(tenant_id, id)`：即使应用层出错，
  跨租户引用也会在数据库层失败。
- Schema 或 Prompt 版本变化时，新结果自然成为新版本，旧版本保留可追溯。

迁移：`0017_lead_extraction_result`（`down_revision = 0016_crm_contact_record`）。
Downgrade 只删除本表与索引，不改动既有表。

## Error propagation strategy

网关抛出的五类错误 **原样向上传播**，服务不做吞掉、不做兜底、不写空结果：

| 分类 | `retryable` | 服务行为 |
| --- | --- | --- |
| `schema_invalid` | 是 | 向上抛出；不持久化；审计 `schema_invalid` |
| `timeout` | 是 | 向上抛出；不持久化；审计 `timeout` |
| `rate_limited` | 是 | 向上抛出；不持久化；审计 `rate_limited` |
| `unavailable` | 是 | 向上抛出；不持久化；审计 `unavailable` |
| `permanent` | 否 | 向上抛出；不持久化；审计 `failed` |

失败时 `repository.commits == 0`，数据库中不会出现该次抽取的新版本。
遇到错误不得把它转成「空抽取」——下游会把空抽取读成「什么都没找到」，
从而静默错误判定线索。

## Summary rules

- 只使用 `LeadExtractionV1` 的字段；不拼接提示词、不拼接未抽取的原始客户文本。
- 可空字段无值时省略，不用 "unknown" 占位；整体置信度始终输出。
- 硬上限 `SUMMARY_MAX_LENGTH = 500`；超长时截断并以 `…` 结尾。
- 摘要是纯函数，同一抽取永远得到同一摘要，便于复现和审计。

## Audit

`AiCallAuditEntry` 由 CF-050 网关在每次调用（成功或失败）写入一次，仅含：
`request_id`、`schema_version`、结果分类、耗时、超时配置、供应商/模型/提示词
版本与 token 计数。它不含提示词、源文本、抽取字段或供应商响应体；测试会断言
原始客户文本标记不出现在审计条目的任何字段或 `repr` 中。

## Tests

- `backend/leads/tests/test_lead_extraction_service.py`（确定性、无数据库）：
  成功抽取字段与摘要、Schema 不合法、真实超时、其余三类错误传播、重复抽取
  新版本、跨租户不可见、摘要长度上限、审计不含敏感字段。
- `backend/leads/tests/test_lead_extraction_result.py`（PostgreSQL 集成）：
  数据库内版本追加、跨租户读取隔离、复合外键拒绝跨租户线索。
