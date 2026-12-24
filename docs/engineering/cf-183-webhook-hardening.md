# CF-183 · 通信 webhook 入口加固与密钥轮换

- 日期：2026年12月13日
- 来源：CF-181 审查的 M1 与低危 L1/L2/L3/L5
- 代码：`apps/api/routers/communication_webhooks.py`、`backend/shared/http.py`、`backend/shared/security/rate_limit.py`、`backend/communication/providers.py`、`backend/communication/webhooks/signature.py`、`backend/communication/suppression_service.py`、`apps/api/request_context.py`

## 入口资源限制

`POST /api/v1/webhooks/email/{provider}` 是无会话的公开入口。处理顺序固定为：

1. **provider 白名单**：`normalize_supported_provider` 使用与数据库 `CHECK` 相同的 `SUPPORTED_PROVIDERS`。未知 provider 返回通用 `401 webhook_unauthorized`，且不读取 body。
2. **限流**：按 `communication-webhook:{provider}:{client_ip}` 的固定窗口计数。超限返回 `429 webhook_rate_limited`，响应不含密钥、签名或租户。CF-205 起可通过 `RATE_LIMIT_STORE=postgres` 使用共享 PostgreSQL 计数器（多副本一致），默认仍为进程内实现；见 [`cf-205-shared-rate-limiter.md`](cf-205-shared-rate-limiter.md)。
3. **请求体上限**：`read_limited_body` 先检查 `Content-Length`，再流式累计，超过 `WEBHOOK_MAX_PAYLOAD_BYTES`（默认 64 KiB）立即返回 `413 webhook_payload_too_large`。限长发生在 HMAC 计算之前。
4. 通过以上门槛后才进入验签与幂等写入。

关键配置（环境变量）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `WEBHOOK_MAX_PAYLOAD_BYTES` | `65536` | 与线索入站共享的请求体上限 |
| `COMMUNICATION_WEBHOOK_RATE_LIMIT_ENABLED` | `true` | 关掉后仅剩 body 上限 |
| `COMMUNICATION_WEBHOOK_RATE_LIMIT_REQUESTS` | `240` | 每窗口每 provider+IP 的合法投递预算 |
| `COMMUNICATION_WEBHOOK_RATE_LIMIT_WINDOW_SECONDS` | `60` | 固定窗口长度 |

调低预算前先确认 provider 的重试策略（多数邮件 provider 在 429 后会指数退避重试，不会丢弃事件）。

## provider webhook 双密钥轮换

`ProviderWebhookConfig` 支持 `secret`（当前）与 `previous_secret`（上一把）。验签对两把密钥都做恒定时间比较，任一对上即通过。

推荐的零窗口轮换步骤：

1. 在 provider 控制台生成新密钥 `K_new`，不要立即删除旧密钥 `K_old`。
2. 部署配置：`secret=K_new`、`previous_secret=K_old`。此时新旧签名的投递都通过。
3. 观察至少一个 provider 重试窗口（建议 ≥ 24 小时），确认不再出现签名失败（`401 webhook_signature_invalid`）。
4. 在 provider 控制台停用 `K_old`。
5. 再次部署：清空 `previous_secret`。

`previous_secret` 不参与 `repr`，不会出现在日志或异常消息中。若怀疑旧密钥泄露，可直接跳过重叠期：移除 `previous_secret` 并立即作废旧密钥，代价是重叠期内到达的投递会被拒绝（provider 会重试）。

## 退订 token

- **日志脱敏**：访问日志只记录 `/api/v1/unsubscribe/[redacted]`，token 不进入日志、不回显在响应。
- **TTL 上限**：`issue_unsubscribe_token(..., max_ttl=...)` 默认上限 30 天（`UNSUBSCRIBE_TOKEN_MAX_TTL_SECONDS` 可配置）。超过上限的签发请求直接失败，避免铸造长期有效的链接。
- **过期语义**：过期 token 仍按既有语义返回 `invalid`，不区分“不存在”与“已过期”，避免枚举。
- token 表在消费/过期后的主动清理属于 OD-29 保留策略（见 CF-181 M4 / CF-185）。
