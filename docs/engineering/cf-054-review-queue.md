# CF-054 复核队列与人工覆盖

## 目标

把 CF-053 产生的 `needs_review` 路由决策变成可查询、可处理的队列，并支持
人工覆盖判定。覆盖是追加式操作，原路由决策行永不被修改。

## 队列语义

`GET /api/v1/reviews/queue` 返回当前租户待复核的线索：

- 每个线索只取**最新**的一条路由决策（按 `created_at`、`id` 排序）；
- 只有最新决策为 `needs_review` 且尚未被覆盖时才进入队列；
- 按进入队列时间（路由决策的 `created_at`）升序返回，最早等待的排在前面；
- 支持 `limit` / `offset` 分页，`source` 来源过滤，`entered_after` /
  `entered_before` 时间窗口过滤。

每条条目返回：路由决策 ID、线索 ID、来源、路由结论、路由理由（含命中的
判定规则 ID）、抽取摘要、策略版本、路由版本与进入队列时间。

## 人工覆盖

`POST /api/v1/reviews/{routing_decision_id}/override`

请求体：

```json
{"outcome": "qualified", "reason": "客户已确认需求"}
```

- `outcome` 只能是 `qualified` 或 `not_qualified`；
- `reason` 必填，去除首尾空白后不能为空，最长 2000 字符；
- 只有 `needs_review` 决策可以被覆盖；自动结论返回 409；
- 同一条决策最多覆盖一次，重复提交返回 409；
- 跨租户或不存在的一律返回 404，不泄露对象存在性。

覆盖记录（表 `lead_review_resolution`）包含：`routing_decision_id`、
`lead_id`、`actor_membership_id`、`original_outcome`、`outcome`、`reason`、
`created_at`。原 `lead_routing_decision` 行保持原样。

## 历史时间线

`GET /api/v1/reviews/leads/{lead_id}/history` 把路由决策与覆盖记录按时间
合并，返回完整时间线；已被覆盖的条目不在队列中，但仍可在历史中看到。

## 权限

- 队列与历史：`review:read`（Viewer 及以上）。
- 人工覆盖：`review:resolve`（Operator 及以上）；只有读权限的 Viewer
  会收到 403 `permission_denied`。

租户范围只来自服务端派生的 `TenantContext`；请求体、查询参数或请求头都
不能指定 `tenant_id`。

## 数据约束

- `(tenant_id, lead_id, routing_decision_id)` 复合外键指向
  `lead_routing_decision (tenant_id, lead_id, id)`；父表为此新增唯一键
  `uq_lead_routing_decision_identity`。
- `(tenant_id, actor_membership_id)` 复合外键指向 `membership (tenant_id, id)`。
- `(tenant_id, lead_id, routing_decision_id)` 唯一，保证一次覆盖。
- `reason` 的 `CHECK` 约束要求去除空白后非空。

## 迁移

`0019_lead_review_resolution`，`down_revision = 0018_lead_routing_decision`。
`upgrade` 创建覆盖表与父表唯一键；`downgrade` 逆序删除。

## 测试

- `backend/leads/tests/test_review_queue.py`：PostgreSQL 集成测试，覆盖队列
  最新决策与覆盖排除、分页/来源/时间过滤、覆盖审计、原决策不变、重复覆盖、
  跨租户 404、非复核目标、空理由与复合外键隔离。
- `tests/test_review_queue_routes.py`：路由契约测试，覆盖服务端租户派生、
  Viewer 403、Operator 覆盖成功、跨租户 404、重复 409、空理由与未知字段 422。
