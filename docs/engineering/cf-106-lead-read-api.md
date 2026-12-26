# CF-106 交付说明：总览摘要 + 线索活动时间线 + 线索详情读取 API

- Issue：[#59](https://github.com/gg320324492-lgtm/clientflow/issues/59)
- 分支：`claude/lead-read-api`
- 状态：已交付（CF-106，Issue #59）
- 前置：CF-024（线索收件箱）、CF-045（运行历史）、CF-051（抽取结果）、CF-053（路由判定）、CF-054（复核队列）

## 目标

为 M7 前端（CF-071 总览页、CF-073 线索详情页）补齐三个只读端点。本次不写任何业务表，不新增迁移，不改变既有端点行为。

| 端点 | 权限 | 用途 |
| --- | --- | --- |
| `GET /api/v1/leads/{lead_id}` | `lead:read` | 线索详情：本体、联系人摘要、最新抽取/路由/复核、CRM 写入状态 |
| `GET /api/v1/leads/{lead_id}/activity` | `lead:read` | 线索活动时间线，游标分页 |
| `GET /api/v1/overview/summary` | `dashboard:read` | 事件驱动的总览计数 |

## 通用读取规则

- **租户范围**：所有查询的第一个条件都是 `auth.context.tenant_id`，由服务端 `TenantContext` 派生。请求参数、请求体与请求头都不能指定 `tenant_id`。
- **不存在与跨租户统一 404**：线索详情与活动端点对「不存在」和「属于其他租户」返回同一个 `404 lead_not_found`，不泄露对象存在性。
- **无权限 403**：缺少对应权限返回 `403 permission_denied`；没有活跃 membership 返回 `403 tenant_access_denied`。
- **只读**：三个端点不重试、不重放、不调用外部 provider、不写任何表。
- **脱敏**：活动摘要与 `payload_metadata`、抽取摘要、复核理由在出站前经过
  `backend.workflows.observability.redaction`，凭据类键（如 `access_token`）替换为
  `[redacted]`，邮箱/电话/令牌样式文本也会被遮蔽。

## 1. 线索详情 `GET /api/v1/leads/{lead_id}`

响应结构：

```json
{
  "lead": {
    "id": "…",
    "source": "web_form",
    "source_external_id": "…",
    "message_summary": "…",
    "lifecycle_state": "new",
    "qualification_state": "needs_review",
    "assigned_membership_id": null,
    "created_at": "…",
    "updated_at": "…"
  },
  "contact": {"id": "…", "display_name": "…", "company": "…"},
  "latest_extraction": {
    "id": "…", "version": 2, "request_id": "…", "provider": "…", "model_id": "…",
    "prompt_version": "…", "schema_version": "…", "summary_strategy_version": "…",
    "extraction": {"budget": 50000}, "summary": "…", "latency_ms": 12,
    "input_tokens": 10, "output_tokens": 5, "created_at": "…"
  },
  "latest_routing": {
    "id": "…", "extraction_result_id": "…", "policy_version": "…",
    "routing_version": "…", "outcome": "needs_review",
    "reasons": [{"rule_id": "budget_threshold", "matched": true}], "created_at": "…"
  },
  "latest_review": {
    "id": "…", "routing_decision_id": "…", "actor_membership_id": "…",
    "original_outcome": "needs_review", "outcome": "qualified",
    "reason": "…", "created_at": "…"
  },
  "crm_write": {
    "id": "…", "provider": "…", "operation_type": "…", "state": "confirmed",
    "attempt_count": 1, "last_error_code": null, "last_error_class": null,
    "external_id": "…", "created_at": "…", "updated_at": "…", "submitted_at": "…"
  }
}
```

选择规则：

- `latest_extraction`：按 `version` 降序，并以 `created_at`、`id` 决胜。抽取结果不可变，每个版本一行。
- `latest_routing`：按 `created_at` 降序，并以 `id` 决胜。
- `latest_review`：按 `created_at` 降序，并以 `id` 决胜；没有人工覆盖时为 `null`。
- `crm_write`：通过 `workflow_run.lead_id` 关联 `external_operation`，取最新一条；该线索没有运行或没有外部操作时为 `null`。响应只包含状态、错误分类与不透明 ID，不包含凭据或请求指纹。
- 各关联对象都可能为 `null`，前端不得假定存在。

## 2. 活动时间线 `GET /api/v1/leads/{lead_id}/activity`

数据源：`lead_activity_event`（append-only）。

查询参数：

- `limit`：默认 25，范围 1–100。越界返回 `422 invalid_filter`。
- `cursor`：不透明游标。非法、被篡改、跨租户或跨线索时返回 `400 invalid_cursor`。

排序与分页：

- 按 `(occurred_at, id)` **降序**，最新事件在前。
- 游标绑定 `(tenant_id, lead_id, occurred_at, id)`，并用应用密钥做 HMAC-SHA256 签名；不能伪造或复用到另一个线索。
- 当 `occurred_at` 相同时，严格用 `id` 决胜；集成测试固定同一时间戳并断言分页无重复、无遗漏。
- 服务端多取一条判断 `has_more`，只在确有余页时返回 `next_cursor`。

响应：

```json
{
  "lead_id": "…",
  "events": [
    {
      "id": "…", "activity_type": "note", "actor_type": "user",
      "actor_id": null, "summary": "…",
      "payload_metadata": {"note": "…", "access_token": "[redacted]"},
      "occurred_at": "…"
    }
  ],
  "next_cursor": "…",
  "has_more": true
}
```

## 3. 总览摘要 `GET /api/v1/overview/summary`

只统计真实存在的行，不计算没有数据支撑的转化率、营收或增长率。

```json
{
  "total_leads": 3,
  "qualification_counts": [
    {"state": "not_started", "count": 0},
    {"state": "processing", "count": 0},
    {"state": "qualified", "count": 1},
    {"state": "needs_review", "count": 2},
    {"state": "unqualified", "count": 0},
    {"state": "error", "count": 0}
  ],
  "pending_review_count": 1,
  "run_failures_last_24h": 1,
  "generated_at": "2026-12-07T12:00:00.123456+00:00",
  "window_hours": 24
}
```

### 指标定义

| 字段 | 定义 |
| --- | --- |
| `total_leads` | 当前租户 `lead` 行数。 |
| `qualification_counts` | `lead` 按 `qualification_state` 分组计数；六个状态全部返回（含 0），顺序与枚举定义一致。 |
| `pending_review_count` | 每个线索只看**最新**一条路由决策（按 `created_at`、`id` 降序取第一条，窗口函数 `row_number()` 实现）；最新决策为 `needs_review` 且尚未被 `lead_review_resolution` 覆盖的线索数。与 CF-054 复核队列的「最新决策优先、已覆盖即出队」语义一致。 |
| `runs_awaiting_review` | 当前租户 `workflow_run` 中状态为 `waiting_for_review` 的运行数（CF-139）。按**运行**计数而非步骤：一个运行可能停多个 `needs_review` 步骤，但运维处理的是运行。`workflow_run` 没有 `deleted_at`；OD-05 通过 lead 级联删除运行，因此不需要额外的软删除过滤。与 `pending_review_count` 是两个不同的数字，不可合并。 |
| `run_failures_last_24h` | `workflow_run` 中状态为 `permanently_failed` 且 `finished_at` 落在最近 24 小时内的运行数。`cancelled` 与 `retryable_failed` 不计入。 |
| `generated_at` | 本次请求从数据库 `now()` 读取的时间戳。 |
| `window_hours` | 固定为 24，与 `run_failures_last_24h` 的统计窗口一致。 |

### 时区

所有时间列都是 `timestamptz`。比较在数据库内完成，`generated_at` 以 UTC（`+00:00`）返回。前端按用户本地时区展示，但服务端不按本地时区截断「今天」。

### 新鲜度

- 不缓存；每次请求实时计算。
- 计数由同一请求事务内的多条 SQL 读取，属于尽力而为的快照；并发写入可能让不同指标在边界上相差一条。需要严格一致快照时应以各明细端点为准。
- 时间比较使用 `backend/shared/database/clock.py` 的 `due_reference`，与数据库写入时钟保持一致，不使用 `datetime.now()`。

## 变更清单

- `backend/leads/domain/detail.py`：详情/活动只读仓储与服务、活动游标编解码、脱敏。
- `backend/leads/domain/overview.py`：总览只读仓储与服务、指标定义。
- `apps/api/routers/leads.py`：新增详情与活动端点及响应模型。
- `apps/api/routers/overview.py`：新增总览端点。
- `apps/api/main.py`：注册 overview 路由。
- `tests/test_lead_read_api_integration.py`：PostgreSQL 集成测试（200 / 403 / 404 / 租户隔离 / 游标确定性 / 脱敏 / 总览计数）。

## 验证

在 worktree 内执行：

```powershell
uv run pytest -q
uv run ruff format --check .
uv run ruff check .
uv run mypy apps backend evals
```

结果见 PR 描述。
