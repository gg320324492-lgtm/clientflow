# CF-065 — 停止条件与回复处理

## 1. 目标

当出现以下任一事件时，终止该线索后续的自动跟进，并留下可按事件时间排序的审计记录：

- 收到回复（`reply`）
- 进入预约/终态（`booking_terminal`）
- 退订（`unsubscribe`）
- 人工暂停（`manual_pause`）
- 策略停止（`policy_stop`）

停止只终止**未来**工作，不重写已经发生的外部副作用，也不代表已发出的邮件被撤销。

## 2. 停止态映射（不新增第二套语义）

本卡不引入新的 workflow 状态。所有停止原因统一映射到既有的
`WorkflowRunState.CANCELLED`，CF-064 的 `SendGate` 已经把它视为
`_RUN_STOPPED_STATES` 成员，因此门禁直接返回
`ReasonCode.WORKFLOW_RUN_STOPPED`。

| 事件 | run 去向 | 说明 |
| --- | --- | --- |
| `reply` | `cancelled` | 客户已回复，自动跟进失去意义 |
| `booking_terminal` | `cancelled` | 线索进入预约或终态 |
| `unsubscribe` | `cancelled` | 抑制行由 CF-108 的 webhook 路径写入；本服务只记录停止 |
| `manual_pause` | `cancelled` | 当前 card 没有恢复 API；新的跟进应创建新的 run |
| `policy_stop` | `cancelled` | 策略层显式停止 |

边界状态：

- `waiting_for_review` 已被门禁视为停止，且状态机没有
  `waiting_for_review → cancelled` 边，因此保持原状态，但停止记录照常写入。
- `succeeded` / `permanently_failed` / `cancelled` 等终端状态不再变更。
- `retryable_failed` 没有直达 `cancelled` 的边，服务在同一事务内先走
  `retryable_failed → queued → cancelled`，两段都是状态机允许的路径。

## 3. 数据模型

表 `workflow_stop`（迁移 `0024_workflow_stop`，`down_revision =
0023_communication_webhook_event`）：

| 列 | 含义 |
| --- | --- |
| `id` | UUID 主键 |
| `tenant_id` | 租户；复合外键约束到 `lead` 与 `workflow_run` |
| `lead_id` | 线索 |
| `workflow_run_id` | 可空；被停止的 run |
| `reason` | `reply / booking_terminal / unsubscribe / manual_pause / policy_stop` |
| `source` | `user / system / integration / provider` |
| `idempotency_key` | 事件幂等键；`(tenant_id, idempotency_key)` 唯一 |
| `occurred_at` | **事件发生时间**，不是插入时间；时间线按它排序 |
| `audit_summary` | 有界摘要（≤500），禁止收件人地址、令牌、回复全文 |
| `payload_metadata` | 受影响 run id、actor id 等追踪字段 |
| `created_at` | 数据库写入时间 |

没有 `updated_at`：停止记录不可修改。

## 4. 幂等与并发

`SqlFollowupStopRepository.insert_stop` 使用
`INSERT ... ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING id`：

- 同一事件重复到达：第二次不写行、不改 run、不加审计事件，返回既有记录；
- 两个进程并发投递同一事件：数据库唯一键决定唯一胜者，失败方在
  `ON CONFLICT` 返回空后读取既有行，不会产生重复审计；
- 不同幂等键的事件即使 run 已停止，也**各自**写入一行，因此晚到的退订不会
  因为早到的人工暂停而丢失。

行等待：停止操作对目标 run 执行 `SELECT ... FOR UPDATE`。不同键并发停止同一个
run 时，后到者在前者提交后读到 `cancelled`，跳过状态迁移但仍写入自己的停止记录。

## 5. 事务

`FollowupStopService.register` 在调用方事务内完成：

1. 校验 lead 属于当前租户；
2. 声明幂等键并写入停止行；
3. 把目标 run（以及 lead 级事件下的所有可停止 run）置为 `cancelled`；
4. 追加一条 `lead_activity_event`（`activity_type=updated`，
   `payload_metadata.kind=followup_stop`）。

任一步失败则整个事务回滚，不会留下“有停止记录但 run 未停止”或相反的状态。
`LeadActivityActorType` 没有 `provider` 值：停止行保留精确的 `provider` 来源，
活动时间线按 `system` 归因。

## 6. API

### `POST /api/v1/leads/{lead_id}/followup-stops`

- 权限：`followup:pause`
- 只允许 `manual_pause` 与 `policy_stop`；其余原因只能由内部事件服务写入。
- `manual_pause` 记录 `source=user` 和当前用户 `actor_id`；
  `policy_stop` 记录 `source=system`。
- 请求可选 `idempotency_key`、`occurred_at`、`workflow_run_id`、
  `audit_summary`；未知字段被拒绝。
- 新人写入返回 `201`；幂等重放返回 `200` 和同一条记录。

### `GET /api/v1/leads/{lead_id}/followup-stops`

- 权限：`lead:read`
- 返回按 `occurred_at DESC, id DESC` 排序的停止历史，即审计时间线。
- 不存在的 lead 返回 `404 lead_not_found`。

响应不回显收件人地址、退订令牌或回复正文。

## 7. 门禁端到端

真实数据库测试同时覆盖：

- 停止后 `SendGate.evaluate` 返回 `allowed=False`，blocker 集合含
  `WORKFLOW_RUN_STOPPED`；
- 退订场景在 CF-108 写入抑制行后，blocker 集合同时含
  `WORKFLOW_RUN_STOPPED` 与 `RECIPIENT_SUPPRESSED`。

`backend/communication/delivery/gate.py` 未修改。

## 8. 验证与变异测试

- `alembic upgrade head → check → downgrade base → upgrade head` 在一次性库
  `clientflow_cf065_migration` 通过，验证后已删除该库。
- 真实数据库测试覆盖乱序到达与并发同键投递。
- 变异 A（停止服务不写停止记录）：新测试 9 个失败。
- 变异 B（移除幂等冲突处理，允许重复写入）：并发投递测试 1 个失败，
  数据库唯一约束拒绝第二次插入。
- 两处变异均已恢复，工作区无残留。

## 9. 风险与未决

- 当前没有“恢复跟进”API；`manual_pause` 与其它停止一样让 run 进入终态。
  如产品需要可恢复暂停，应新增独立 card，并重新评估状态机。
- lead 级停止（未指定 `workflow_run_id`）会取消该 lead 当前所有可停止 run，
  停止行关联最近一个 run；全部 run id 保存在 `payload_metadata`。
- `occurred_at` 由事件提供。已停止 run 的 `finished_at` 使用数据库时钟，
  避免晚到事件早于 `started_at` 时违反 CHECK 约束。
- 退订抑制仍由 CF-108 写；本服务不重复写抑制行。
- 基线 `tests/test_retry_proposal_integration.py` 有 3 个 `backoff_active`
  失败，在未改动的 `main@427e995` 上同样复现，与本卡无关。
