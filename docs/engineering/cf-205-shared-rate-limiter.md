# CF-205 · 多副本共享限流器

- 日期：2026年12月24日
- 来源：CF-186 RC2 审计条件 C5/C7（「多副本部署前替换进程内限流」）
- 代码：`backend/shared/security/rate_limit.py`、`backend/shared/security/rate_limit_models.py`、迁移 `0042_rate_limit_window`、`apps/api/main.py`、`apps/api/routers/auth.py`、`apps/api/routers/communication_webhooks.py`、`apps/api/routers/webhooks.py`、`backend/leads/intake/service.py`

## 背景

此前登录/回调、线索入站 webhook、通信 provider webhook 三处限流都使用进程内
`FixedWindowRateLimiter`：多副本部署时每个副本各自计数，限流阈值被放大为副本数倍。
CF-186 将这一点列为多副本前必须解决的遗留（C7）。

## 实现

| 组件 | 说明 |
| --- | --- |
| `AsyncRateLimiter` | 路由与服务 await 的统一接口（`aallow(key)`）；`FixedWindowRateLimiter` 保留为默认内存实现并同步兼容旧的 `allow` |
| `PostgresFixedWindowRateLimiter` | 单条原子 `INSERT ... ON CONFLICT DO UPDATE` 更新 `rate_limit_window`，窗口按 `window_seconds` 对齐到 epoch 边界，所有副本对边界与计数达成一致 |
| `rate_limit_window` 表 | `bucket_key` 主键、`window_start`、`count`、`expires_at`（带索引）；`CHECK (count >= 0)`；迁移 `0042_rate_limit_window` |
| 过期清理 | 过期的行（`expires_at < now`）由 `aallow` 在每副本每 `prune_interval_seconds`（默认 60s）最多触发一次 `prune_expired()` 清理；也可手动调用，避免表无限增长 |
| 存储选择 | `RATE_LIMIT_STORE=memory`（默认，单机/测试兼容）或 `postgres`（多副本共享） |
| 失败策略 | `RATE_LIMIT_FAIL_OPEN` 默认 `true`：共享存储不可达时放行并写 warning 日志（`clientflow.security.rate_limit`，事件 `rate_limit_store_unavailable`）。理由：数据库故障已使受保护路径本身降级，再把所有人 429 锁死没有额外安全收益；`false` 时 fail-closed |

## 配置

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `RATE_LIMIT_STORE` | `memory` | `memory` 或 `postgres` |
| `RATE_LIMIT_FAIL_OPEN` | `true` | 共享存储不可用时的策略 |

多副本部署要求：所有 API 副本必须指向同一个 PostgreSQL、设置相同的
`RATE_LIMIT_STORE=postgres`，并在迁移门禁（`migrate` 一次性容器）中包含
`0042_rate_limit_window`。单副本或本地测试保持默认 `memory` 即可，无需迁移。

## 测试

- `tests/test_rate_limit.py`：内存实现的单位测试与 `build_rate_limiter` 选择逻辑。
- `tests/test_rate_limit_postgres.py`（`pytest.mark.integration`）：窗口内计数与拒绝、窗口滚动重置、两个 limiter 实例共享同一计数器、并发 20 次请求恰好放行 limit 次、过期清理与保留存活行、两个 App 实例共享同一登录预算、共享存储不可用时的 fail-open/fail-closed 行为。
- 迁移由 CI 的 Database 作业执行 `upgrade head → check → downgrade base → upgrade head` 验证。
