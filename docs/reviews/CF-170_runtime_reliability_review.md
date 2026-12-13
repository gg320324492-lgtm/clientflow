# CF-170 · 可靠性审查 — 工作流运行时与保留清理

- 日期：2026年12月13日
- 范围：`backend/workflows/runtime/`（dispatcher / worker / leasing / scheduler / retry_service / invariants 等）、`apps/worker/`（main / soft_delete / purge / stuck_runs / extract_retry）、`apps/scheduler/`（maintenance）、`backend/leads/qualification/recovery.py`、软删除列与相关迁移/测试。
- 性质：只读审查。未修改任何业务代码；本文件是唯一新增。
- 测试执行：未运行测试套件（运行时集成测试需要一次性 PostgreSQL schema，本卡只读不拉起服务）；结论基于逐行代码阅读与既有测试的断言比对。

## 结论摘要（pilot 风险等级：中）

并发与幂等的**骨架是扎实的**：租约谓词（`id + status=processing + lease_owner`）让过期 worker 永远无法完成工作；`FOR UPDATE SKIP LOCKED` 保证 claim 原子；`durable_job` 唯一键 + `ON CONFLICT DO NOTHING` 让重复 tick / 双 scheduler 收敛；CF-123 把 due/expiry 比较统一到数据库时钟；步骤执行前在锁内重检运行与前置条件；状态机 append-only。

风险集中在四类：

1. **批量租约一次性起算 + 串行处理 + 全系统无人调用 `renew`**（H1）：批内靠后的行几乎必然超租，靠 handler 幂等性兜底，但这是结构性的重复执行隐患。
2. **两类「无路可走」断链**（H2、M4）：步骤 `running` 无 live job、或 `retryable_failed` 步骤的 job 已 FAILED——两者都无自动恢复路径，且 `invariants` / `stuck-runs` 会把其中后者报成「健康」。
3. **死信缺出口**（M2）：FAILED outbox 事件既不会被重驱动也不会被清理，其 lead 的提取 job 永远不会入队，`extract-retry` 也救不了（job 不存在）。
4. **失败可见性不足**（M3、M7）：worker 吞掉异常 traceback，scheduler/worker 无 logging，`run_forever` 无异常保护。

对 pilot 规模这些都不阻塞；按商用标准上线多实例 worker 前应先修 H1 与 M2。

---

## 发现列表（按严重度）

### 高

#### H1 · 批量租约在 claim 时一次性起算，处理串行，且没有任何 handler 调用 `renew`

- 位置：[worker.py:721-745](../../backend/workflows/runtime/worker.py)（`run_once`）、[dispatcher.py:638-652](../../backend/workflows/runtime/dispatcher.py)（`DurableDispatcher.claim`）、[dispatcher.py:142](../../backend/workflows/runtime/dispatcher.py)（`lease_deadline` 在 claim 事务内统一写入）、[dispatcher.py:155/450](../../backend/workflows/runtime/dispatcher.py)（`renew` 仅测试调用）。
- 触发条件：一次 tick 认领 `limit` 行（默认 10），所有行的 `lease_expires_at = now + 60s` 在 **claim 事务内同时写定**，随后 handler 逐行串行执行。任一 handler 慢（AI 提取 gateway 超时默认 30s：`backend/leads/qualification/ports.py:18`；或 DB 抖动）即挤占后续行的租约窗口。
- 影响：批内第 N 行在未处理前租约已过期 → handler 仍在无租约状态下执行副作用 → `complete` 因 `_owned` 谓词失败抛 `LeaseLostError`（计入 `lost_leases`），scheduler 的 `sweep_expired` 把该行放回 pending → 另一次 tick 重复执行。当前所有 handler 恰好幂等（dispatch/execute/wait 看状态机、extract 看 `get_latest`、outbox handler 看唯一键），所以**今天不产生错误数据**，但产生：系统性 `lost_leases` 噪声、重复 AI provider 调用（见 L1 的竞态窗口）、以及一条隐性约定——**未来任何非幂等 handler 接入即产生重复副作用**。
- 建议：
  1. 处理每行前调用 `renew`（API 已存在），或把「claim → process」改为逐行 claim（每行一个新租约起点）；
  2. 或在 `run_once` 文档与 handler 契约中强制「handler 必须幂等 + 必须 ≤ lease_seconds」，并加一条守卫测试（慢 handler 突变测试）。

复现建议：构造一个 `handle` 内 `asyncio.sleep(70)` 的 handler 注册进 `build_default_handlers` 等价 registry，`run_once(limit=2)`，断言第二行 `lost_leases == 1` 且 `durable_job` 被 sweep 回 pending。

#### H2 · 步骤 `running`（有 open attempt）时 job 进入 FAILED 终态 → 步骤断链，且无自动恢复

- 位置：[worker.py:429-453](../../backend/workflows/runtime/worker.py)（`begin_step_attempt` 提交后执行 executor / `_apply_result`）、[dispatcher.py:525-542](../../backend/workflows/runtime/dispatcher.py)（`fail` 终态化）、[scheduler.py:90-94](../../backend/workflows/runtime/scheduler.py)（`_BLOCKING_JOB_STATUSES` 含 FAILED）、[service.py:1016-1042](../../backend/workflows/runtime/service.py)（`begin_step_attempt`）、[retry_service.py:53-58](../../backend/workflows/runtime/retry_service.py)（重试前置只接受 `retryable_failed` / `needs_review`）。
- 触发条件：worker 在 `begin_step_attempt` 已提交（步骤 → `running`、attempt → `STARTED`）之后、`finish_step_attempt` 之前崩溃，或 `_apply_result` / finish 连续 5 次（`max_attempts`）抛出非 `WorkflowRuntimeError` 异常（如瞬时 DB 故障被 `run_once` 的泛化 `except` 转成 `handler_error` retry）→ job 经 `attempts >= max_attempts` 进入 FAILED 终态。
- 影响：步骤停在 `running`，attempt 停在 `STARTED`；scheduler 的 `_enqueue_startable_steps` 只物化 `pending` 步骤，FAILED job 又被 `_BLOCKING_JOB_STATUSES` 视为 blocking——没有任何自动路径再执行该步骤；`retry_service` 因步骤不是 `retryable_failed` 而拒绝手动重试。run 永远 `running`。恢复手段只剩 `stuck-runs` 人工发现 + 直改数据库。
- 建议：worker 收到 `begin_step_attempt` 成功但 executor 前后异常时，优先把步骤落为 `retryable_failed`（状态机允许 `running → retryable_failed`）再返回 retry；或让 scheduler 对「`running` 步骤且无 live job」物化恢复 job。

复现建议：在 executor 注册一个抛异常的假 executor，把 `DurableDispatcher(max_attempts=1)` 注入 worker，跑一次 tick 后断言：step `running`、job `failed`、再跑 scheduler + worker 各一次 step 仍不推进。

---

### 中

#### M1 · 重试退避的 `available_at` 用进程时钟，违背 CF-123 的单一时钟原则

- 位置：[dispatcher.py:678](../../backend/workflows/runtime/dispatcher.py) — `available_at=self._clock() + delay`（默认 `utc_now()`，应用主机钟）。
- 触发条件：任何 handler 返回 retry 且未达 `max_attempts`。
- 影响：`backend/shared/database/clock.py` 的整个设计目标是「比较用写值的那口钟」；这里退避时间戳用应用钟写入，claim 比较却用 DB 钟。应用钟超前 DB 时退避被吞掉（立即重试风暴），滞后时退避被拉长。
- 建议：改为 `queue.retry(work, error_code=..., available_at=due_reference(None) + delay)`（`func.now() + interval`，让 DB 钟写值），或在 `fail()` 内显式传 `now=None` 语义。

#### M2 · FAILED outbox 事件既无重驱动也无清理，其 lead 的提取永远不会发生

- 位置：[dispatcher.py:230-248](../../backend/workflows/runtime/dispatcher.py)（`fail` 终态化 outbox 行）、[dispatcher.py:249-268](../../backend/workflows/runtime/dispatcher.py)（`sweep_expired` 只救 PROCESSING）、[purge.py:368-374](../../apps/worker/purge.py)（outbox 只清 PUBLISHED）、[recovery.py:163-173](../../backend/leads/qualification/recovery.py)（extract-retry 只扫 FAILED **durable_job**）。
- 触发条件：`LeadSourceOutboxHandler` 连续 5 次失败（如接受事件后 DB 中断超过退避窗口 30+60+90+120+150 ≈ 7.5 分钟，或连续 `handler_error`）。
- 影响：事件停在 FAILED；提取 job 从未被 enqueue，`extract-retry` 扫不到（它只看 `durable_job`）；`Qualify` 步骤永远 `node_qualify_extraction_missing`。同时 FAILED 行永久滞留 `outbox_event`（purge 只删 PUBLISHED），无监控口径。
- 建议：给 `extract-retry`（或新维护命令）加一条「FAILED outbox `lead.source.received` 事件 → 重置 pending」的路径；purge 决策是否随 outbox_days 清理 FAILED 行（清理前应先有重驱动出口）；监控 `outbox_event.status='failed'` 计数。

#### M3 · worker 吞掉异常细节，全链路无 logging

- 位置：[worker.py:735-736](../../backend/workflows/runtime/worker.py) — `except Exception: result = HandlerResult.retry("handler_error")`，traceback 无任何记录；全仓库 `logging` 仅 `apps/api/routers/health.py` 使用；scheduler/worker 全靠 stdout JSON。
- 触发条件：任意 handler 未预期异常。
- 影响：`last_error_code='handler_error'` 无从定位根因；检查点 6（失败被吞）在此成立——不报警、不留痕、只默默消耗 attempt 预算，5 次后终态化（进而触发 H2/M2 断链）。
- 建议：在该 `except` 加 `logging.exception`（或至少 `traceback` 摘要进结构化输出）；`TickResult` 增加 `errors` 明细字段。

#### M4 · `invariants` 对 `retryable_failed` 步骤的「有路」判断与 scheduler 实际行为矛盾（假阴性）

- 位置：[invariants.py:16-18](../../backend/workflows/runtime/invariants.py) 与 [invariants.py:154-156](../../backend/workflows/runtime/invariants.py)（`_SCHEDULABLE_STEP_STATES` 含 `retryable_failed` 即算有路）；对照 [scheduler.py:90-94, 209-219](../../backend/workflows/runtime/scheduler.py)（`~job_exists`，而 `job_exists` 把 FAILED 也算 blocking）。
- 触发条件：步骤 retryable 失败且 job 已耗尽 attempts 进入 FAILED（job 退避重试 5 次后终态化）。
- 影响：`stuck-runs` 把该 run 报成「有路」（因为有 `retryable_failed` 步骤），但 scheduler 因 FAILED job blocking 永远不会补队——实际唯一出路是人工 retry 接口。监控口径失真：真正断链的 run 不进报告。
- 建议：`_has_path_forward` 对 `pending`/`retryable_failed` 步骤改为要求存在 live（PENDING/PROCESSING）job，与 scheduler 的 blocking 集合对齐；或让 scheduler 对「retryable_failed 步骤 + FAILED job」自动物化新 job（若产品上接受自动重试）。

#### M5 · soft-delete / purge 每表单事务内做全量批量循环，大表产生长事务

- 位置：[soft_delete.py:351-383](../../apps/worker/soft_delete.py)（`session.begin()` 内 `while True` 批量 UPDATE + 审计行）、[purge.py:418-497](../../apps/worker/purge.py)（同样形态，且事务内含 `ALTER TABLE ... DISABLE/ENABLE TRIGGER`）。
- 触发条件：单表符合条件行数大（首次对存量数据执行 retention 时最典型）。
- 影响：`batch_size=1000` 的分批没有换来锁释放——所有批次共享一个事务直到 commit，行锁与（purge 场景）`ACCESS EXCLUSIVE`（DDL 需要的表锁）持续到整表完成；长事务还膨胀 vacuum 滞后。崩溃则整表回滚，重跑从头再来（幂等但耗时）。
- 建议：每批一个事务（批间提交），审计行随批提交（`_processed_rows` 的汇总逻辑本就按 run_id 从审计表求和，天然支持）；purge 的 trigger 旁路改为「每批短事务 + 会话级 `SET LOCAL`」或接受现状但给 schedule 行加心跳。

#### M6 · `lead.qualification.extract` job 不随 lead 清理，`durable_job` 孤儿行永久积累

- 位置：[purge.py:93-102](../../apps/worker/purge.py)（`RUN_BOUND_JOB_TYPES` / `STEP_BOUND_JOB_TYPES` 未含 extract 类型）、[purge.py:457-477](../../apps/worker/purge.py)（`job_scope` 删除逻辑）、[worker.py:187-196](../../backend/workflows/runtime/worker.py)（extract job 的 `aggregate_id` 是 **lead id**）。
- 触发条件：lead 被 purge（其 extract job 可能仍处任意状态——job 表对 aggregate 无外键）。
- 影响：仅数据膨胀与报表口径污染（`counts` 的 done/failed 计入已删除 lead 的 job）；无正确性风险（新 lead 新 UUID，唯一键不冲突）。注意：lead 删除时其 job **不应**被 reactivate——现状恰好安全，只是没人删。
- 建议：purge 的 lead spec 增加 `job_scope` 语义或单独删除 `job_type='lead.qualification.extract' AND aggregate_id IN (batch_ids)`。

#### M7 · `run_forever` 与 worker 主循环无异常保护，一次瞬时 DB 故障即退出

- 位置：[worker.py:764-769](../../backend/workflows/runtime/worker.py)（`while True: run_once(...)`，`claim_due` 抛错直接冒泡）、[apps/worker/main.py:93-109](../../apps/worker/main.py)（无重试）。
- 触发条件：DB 短暂不可达 / 连接池耗尽时恰逢 tick 开始。
- 影响：进程退出；文档明说依赖部署侧 process supervisor（`--forever` 是显式 opt-in），pilot 可接受，但 supervisor 缺位时队列静默停摆——而队列停摆无告警（M3 同源）。
- 建议：`run_forever` 内对 `run_once` 捕获异常、记日志、退避后继续；或至少在退出码/日志上让 supervisor 可区分「干净退出」与「崩溃」。

---

### 低

#### L1 · 租约过期竞态下可能重复调用 AI 提取（有唯一约束兜底）

- 位置：[worker.py:281-309](../../backend/workflows/runtime/worker.py)（`get_latest` 检查 → gateway 调用 → append）。
- 触发条件：worker A 的租约过期后被 sweep 回 pending，worker B 认领并在 A 的 gateway 调用返回**前**完成 `get_latest`（读到 None），两者都调 provider 并 append。
- 影响：一次重复 provider 花费；两行并发 append 同版本号，后者 flush 触发 `uq_lead_extraction_result_version` IntegrityError → 被 `run_once` 泛化 except 转 retry → 下次 `get_latest` 命中即收敛。最终状态正确。
- 建议：H1 修复（处理前 renew）后此窗口自然关闭；可不单独处理。

#### L2 · 手动运行 retention CLI 绕过 advisory lock

- 位置：[maintenance.py:292-305](../../apps/scheduler/maintenance.py)（锁只在 scheduler tick 路径）。
- 影响：手动 `soft-delete --apply` 与调度运行并发时无互斥；但两个 runner 的条件都排除已标记行（UPDATE WHERE `deleted_at IS NULL`），READ COMMITTED 下重评 WHERE，最坏 0 行更新——幂等兜底成立。仅审计行可能交错（run_id 不同，可区分）。
- 建议：文档注明「手动执行应避开调度窗口」即可。

---

## 已验证为安全的检查点

| 检查点 | 结论 | 证据 |
| --- | --- | --- |
| 双 worker 并发认领同一作业 | **安全** | claim 单事务 + `FOR UPDATE SKIP LOCKED`（[dispatcher.py:127-153](../../backend/workflows/runtime/dispatcher.py)、[422-448](../../backend/workflows/runtime/dispatcher.py)）；两 worker 分批不重复 |
| 过期 worker 完成工作 | **不可能** | 所有收尾谓词含 `status=processing + lease_owner=本worker`（`_owned`，[dispatcher.py:609-615](../../backend/workflows/runtime/dispatcher.py)），rowcount≠1 即 `LeaseLostError` |
| 续租失败后的行为 | **正确但不被使用** | `renew` 要求 `lease_expires_at > now` 严格比较，失败抛 `LeaseLostError`；与 sweep 的 `<=` 边界互补。**但生产代码零调用**（见 H1） |
| outbox / durable job 重复投递、重复 tick | **收敛** | `(tenant_id, job_type, aggregate_id)` 唯一键 + `ON CONFLICT DO NOTHING` + 冲突后重读（[dispatcher.py:360-405](../../backend/workflows/runtime/dispatcher.py)）；outbox 靠 intake 幂等键（`uq_lead_source_event_tenant_endpoint_idempotency`） |
| 崩溃恢复后事件/作业状态 | **收敛（除 H2 断链）** | `RecoverySweeper` 幂等、只回 pending 不执行业务（[recovery.py](../../backend/workflows/runtime/recovery.py)）；各 handler 对重执行幂等；步骤 attempt append-only（[service.py:1046-1063](../../backend/workflows/runtime/service.py)） |
| `reactivate=True` 边界 | **安全** | 只重置 COMPLETED/FAILED，`processing` 永不触碰、attempts 归零仅限终态（[dispatcher.py:390-400](../../backend/workflows/runtime/dispatcher.py)）；extract-retry 只扫 FAILED（[recovery.py:163-173](../../backend/leads/qualification/recovery.py)） |
| attempts / max_attempts / 错误码 | **一致** | claim 时 `attempts += 1`，`fail(permanent or attempts>=max)`；RETRY→自动退避、FAILED→终态、`permanent=True` 直达终态（[dispatcher.py:665-678](../../backend/workflows/runtime/dispatcher.py)）；错误码全链路落 `last_error_code` |
| 调度器多实例 | **安全** | `DueJobScheduler` 无锁但候选读取 + 幂等 enqueue 收敛；retention maintenance 用 per-task `pg_try_advisory_lock`（[maintenance.py:292-305](../../apps/scheduler/maintenance.py)） |
| 进程死亡后的运行记录收敛 | **部分** | maintenance 的 `running` 行有 lock+时长双条件 abandoned 收割且 `next_run_at` 照常推进（防 crash-loop，[maintenance.py:190-210](../../apps/scheduler/maintenance.py)）；workflow run 侧见 H2/M4 |
| 软删除复合外键与级联 | **安全** | lead↔contact、run↔lead、extraction↔lead 均复合（tenant, id）FK；`lead_source_event.lead_id` 为 `SET NULL` 保账本；contact 有年龄基 blocking 卫兵，dry-run 与 apply 计数一致（[soft_delete.py:291-306](../../apps/worker/soft_delete.py)、[purge.py:301-312](../../apps/worker/purge.py)） |
| purge 可重入性与触发器旁路 | **安全** | 条件幂等（删过即不匹配）；trigger DISABLE/ENABLE 与删除同事务，DDL 事务性回滚（[purge.py:27-36, 418-432](../../apps/worker/purge.py)）；保留表（幂等账本、suppression）显式排除 |
| 状态机/锁定顺序 | **安全** | 全路径 run→step 锁序（CF-132 注释贯穿 [service.py:871-894, 1114-1128](../../backend/workflows/runtime/service.py)）；`step_start_state` 在锁内重检（[service.py:667-680](../../backend/workflows/runtime/service.py)） |

---

## 复现 / 压测建议

1. **H1（租约耗尽）**：注册 `asyncio.sleep(70)` 的慢 handler，`run_once(limit=3)`；断言 `lost_leases ≥ 1`、被丢行被 sweep 回 pending、第二 tick 重复执行。可作为守卫测试常驻。
2. **H2（断链）**：`max_attempts=1` + 抛异常 executor → 断言 step `running`/job `failed` 后，scheduler + worker 任意多轮不再推进；再用 `find_stuck_runs` 验证（当前它**不**报告该 run——这是 M4 的一部分）。
3. **M2（死信）**：mock outbox handler 连续抛错 5 次 → 断言事件 FAILED 后 `extract-retry` 报告为空、`counts` 无出口。
4. **并发压测（上线前）**：2 个 worker 进程 + 1 个 scheduler 对同一库跑 `--forever`，灌入 N≥1000 个 lead，断言：每 lead 恰好 1 条 `lead_extraction_result`、`outbox_event` 无 FAILED、`uq_lead_extraction_result_version` 零冲突、`find_stuck_runs` 为空。
5. **M5（长事务观测）**：对 10 万行构造 soft-delete apply，`pg_stat_activity` 观察 `xact_start` 时长与锁等待。

## 修复优先级建议

1. H1（renew 或逐行 claim）— 上多实例前必修。
2. M2（FAILED outbox 出口）+ M4（invariants 对齐 blocking 语义）— 消除「静默断链且监控失真」组合。
3. M3（logging）— 半天工作量，为以上一切提供可见性。
4. H2、M1、M5-M7 随后；L1/L2 记录即可。
