# CF-050 — AI gateway and versioned extraction schema

- **Status:** Implemented (CF-050)
- **Scope:** `backend/leads/qualification/` (L3)
- **Related:** [ADR-107](../adr/ADR-107-ai-gateway.md), [repository structure](repository-structure.md), [roadmap](../plans/roadmap.md) (M5)
- **Issue:** [#25](https://github.com/gg320324492-lgtm/clientflow/issues/25)

## Purpose

M5 的基础设施层：一个可替换、可测试、不依赖真实 AI 服务的网关抽象，
以及线索抽取用的版本化结构化输出 Schema。本卡不实现抽取逻辑（CF-051）、
判定规则（CF-052）或复核队列（CF-054）。

## Port contract

`AiGatewayPort` 只有一个方法：

```python
async def extract_lead_fields(request: ExtractionRequest) -> ProviderExtractionResponse
```

- 适配器（未来真实供应商）只负责一次模型调用，返回**未校验**的原始
  `payload` 以及 `provider` / `model_id` / `prompt_version` / `usage`。
- 校验、超时、错误分类和审计由 `AiGateway` 门面统一执行，适配器不得自行
  重试或"修复"输出。
- `ExtractionRequest` 携带 `request_id`、`lead_text`、`schema_version` 和
  `timeout_seconds`。`lead_text` 是不可信数据，只传给适配器，绝不进入审计。

本卡只提供 `MockAiGateway`；真实供应商实现需要 OD-16（模型供应商、区域与
数据处理条款）批准后才能加入。OD-16 已于 2026-12-09 批准为 Azure OpenAI、
Sweden Central，且部署类型必须是 `DataZoneStandard` 或 `Standard`——不得使用
`GlobalStandard`，否则数据可能在任何 Azure 区域处理，与 OD-06 冲突。见
[DECISION-20261209-02](../decisions/DECISION-20261209-02-od16a-azure-openai.md)。

## Structured output schema

`LeadExtractionV1`（`lead_extraction.v1`）字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `contact_name` | `ExtractedField` | 联系人姓名 |
| `company` | `ExtractedField` | 公司 |
| `intent` | `ExtractedField` | 意向 |
| `key_needs` | `tuple[str, ...]` | 关键需求，最多 20 条 |
| `budget_signal` | `ExtractedField` | 预算信号 |
| `timeline` | `ExtractedField` | 时间线 |
| `confidence` | `float` (0–1) | 整体置信度，供 CF-053 路由 |

规则：

- **未知字段一律拒绝**：每个模型都设置 `extra="forbid"`，顶层和嵌套都适用。
- **可空但不猜测**：`ExtractedField.value is None` 表示"原文没有依据"；
  空串/纯空白被拒绝；`value` 为 `None` 时 `confidence` 必须同为 `None`。
- **必需属性**：所有字段必须在 payload 中出现，缺失键视为 malformed，而不是
  空值。
- **版本化**：payload 内嵌 `schema_version` 必须与调用方请求的版本一致；
  新版本通过新增模型类和 `EXTRACTION_SCHEMAS` 条目引入，旧版本语义不变。
- 校验结果模型是 frozen 的，可作为不可变快照向下游传递。

## Error taxonomy

所有失败都通过 `AiGatewayError` 子类抛出，绝不返回空抽取结果。

| 分类 | 触发 | retryable |
| --- | --- | --- |
| `schema_invalid` | 模型输出不符合 Schema（未知字段、类型错误、缺失键、空值、版本不一致） | 是（CF-051 的有界修复重试） |
| `timeout` | 超过调用截止时间（`asyncio.timeout`） | 是 |
| `rate_limited` | 供应商限流，可携带 `retry_after_seconds` | 是 |
| `unavailable` | 供应商不可达或暂时故障 | 是 |
| `permanent` | 配置、鉴权或模型错误 | 否 |

适配器在自身边界把供应商错误翻译为上述分类；调用方只看到分类、可重试性和
安全消息，看不到原始响应体。Schema 校验错误消息只包含字段路径和错误类型，
不包含任何字段值。

## Audit

`AiGateway` 每次调用（成功或失败）写入恰好一条 `AiCallAuditEntry`：

`request_id`、`schema_version`、`outcome`、`latency_ms`、`started_at`、
`timeout_seconds`、`provider`、`model_id`、`prompt_version`、
`error_category`、`input_tokens`、`output_tokens`。

条目中**没有**提示词、源文本、抽取值或供应商响应体。持久化通过
`AiAuditSink` 端口注入；本卡提供有界的 `InMemoryAiAuditLog` 供测试与本地
开发使用。

## Why mock is sufficient for downstream

CF-051/CF-052/CF-053 的测试需要的是**确定性的模型输出**，而不是真实模型：
Schema 校验、错误分类、置信度路由和判定规则都可以用脚本化的固定 payload、
固定错误和固定延迟完整覆盖。`MockAiGateway` 按脚本顺序返回结果，脚本耗尽时
直接失败（而不是静默返回随机或空结果）。真实适配器是唯一尚未验证的部分，
但它被隔离在 `AiGatewayPort` 之后，加入时不会改变下游代码。

## No migration

本卡不新增表。审计持久化的数据库形态要等 CF-051/CF-052 的
`QualificationResult` 结果快照一起确定，现在建表会固化一个没有消费方的
Schema；`AiAuditSink` 端口已经为后续数据库实现留好替换点。

## Verification

- `uv run pytest -q`：689 passed
- `uv run ruff format --check .`、`uv run ruff check .`、`uv run mypy apps backend`：通过
- 新增测试：Schema 成功/失败校验、未知字段拒绝、超时/限流/不可用/永久
  失败分类、确定性 mock、审计字段与脱敏
