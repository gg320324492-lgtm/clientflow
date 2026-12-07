# CF-061 — 租户级抑制与退订服务

- **Issue:** [#33](https://github.com/gg320324492-lgtm/clientflow/issues/33)
- **Milestone:** M6 — Safe Communication
- **状态:** 实现完成，等待评审
- **前置:** [CF-060 通信策略模型](./cf-060-communication-policy.md)（PR #186）

## 1. 目标与本卡边界

本卡提供 M6 的第二道发送门禁：记录退订、投诉、硬退信与人工拉黑，并提供
「发送前立即检查」的判定原语与一次性退订令牌。

抑制记录与 CF-060 的许可证据是**两套独立事实**：

- 许可证据回答「有没有可依据的同意」；
- 抑制记录回答「收件人是否明确要求或已被证明不能再联系」。

两者都不能替代对方。缺少抑制记录只表示「未抑制」，调用方仍必须运行
CF-060 策略引擎；任一关卡阻止，整体就阻止。

本卡明确不做：

| 能力 | 归属 |
|---|---|
| 发送时门禁的组合入口 | CF-064 |
| 邮件适配器与实际发送 | CF-063 |
| 供应商 webhook 接收、签名校验、退订 HTTP 入口 | CF-108 |
| 前端展示与人工操作 UI | 后续卡片 |
| 撤销抑制（un-suppress） | 尚未批准；未来只能以新的追加记录表达 |

因此本包只包含：两张存储表、纯函数判定、追加式写入与令牌签发/核销服务。

## 2. 数据模型

两张表都带 `tenant_id`，并通过 `tenant.id` 外键保证租户归属。

### 2.1 `communication_suppression`（append-only）

| 列 | 含义 |
|---|---|
| `recipient_identifier` | 规范化收件人标识（`strip` + `casefold`）；仅用于检索，不得出现在日志、异常或 API 响应 |
| `channel` | 首期固定 `email` |
| `reason` | `unsubscribed` / `complained` / `hard_bounced` / `manual` |
| `source` | `user` / `import` / `provider` / `system` |
| `captured_at` | 抑制事件发生时刻（带时区） |
| `evidence_ref` | 指向供应商事件、导入批次或人工工单的不透明引用 |
| `policy_version` | 事件发生时所依据的策略版本 |
| `created_at` | 行写入时刻 |

关键约束：

- **没有指向 `lead` 或 `contact` 的外键。** 抑制独立于线索存在；删除线索、
  删除联系人、级联清理都不能让抑制失效。这是本卡的验收核心。
- **复合唯一性允许历史。** `(tenant_id, recipient_identifier, channel,
  captured_at, reason, evidence_ref)` 只阻止完全重复的同一条事件；同一收件人
  在不同时间、不同原因下的多次抑制全部保留。
- **只读历史。** 数据库触发器拒绝 `UPDATE` 与 `DELETE`。撤销只能通过新增
  记录表达，不能改写或删除历史。
- 判定读取按 `(captured_at, id)` 取最新一条；输入顺序不影响结果。

### 2.2 `communication_unsubscribe_token`

| 列 | 含义 |
|---|---|
| `token_hash` | 令牌明文的 SHA-256（64 位小写十六进制）；**不存明文** |
| `recipient_identifier` | 令牌绑定的规范化收件人标识 |
| `channel` | 令牌适用的渠道 |
| `issued_at` / `expires_at` | 签发与过期时刻（带时区） |
| `consumed_at` | 首次核销时刻；唯一可变列，用于防重放 |
| `created_at` | 行写入时刻 |

`(tenant_id, token_hash)` 唯一。核销是一个带条件的原子 `UPDATE ... RETURNING`：
只有「同租户、同渠道、未核销、未过期」的行会被命中，因此并发调用最多成功一次。
第二次调用返回 `UnsubscribeTokenAlreadyUsedError`；过期返回
`UnsubscribeTokenExpiredError`；未知令牌、跨租户或跨渠道统一返回
`UnsubscribeTokenInvalidError`，不透露令牌是否存在。

## 3. 服务接口

纯函数（`backend/communication/suppression.py`）：

```python
evaluate_suppression(
    records, *, recipient_identifier, channel, as_of=None
) -> SuppressionDecision
```

- 不访问数据库、不读系统时钟；相同输入永远相同输出。
- 返回结构只含「是否抑制、原因、来源、证据时间、记录 id」，不含收件人标识。
- 无匹配记录时返回 `suppressed=False`，这是「未抑制」，不是「允许发送」。

仓储服务（`backend/communication/suppression_service.py`）：

```python
append_suppression(session, *, tenant_id, recipient_identifier, channel,
                   reason, source, captured_at, evidence_ref, policy_version)
is_suppressed(session, *, tenant_id, recipient_identifier, channel, now=None)
issue_unsubscribe_token(session, *, tenant_id, recipient_identifier, channel,
                        issued_at, expires_at)
consume_unsubscribe_token(session, *, tenant_id, token, channel, now=None)
```

所有时间比较都走
[`backend/shared/database/clock.py`](../../backend/shared/database/clock.py) 的
`due_reference`：生产环境默认使用数据库时钟，测试可注入显式 `now`。服务中
没有 `datetime.now()`。

异常消息只包含状态描述，不含收件人、令牌或哈希。

## 4. 抑制原因的语义

| 原因 | 触发方 | 语义 | 可否人工撤销 |
|---|---|---|---|
| `unsubscribed` | 收件人 | 收件人主动退订该渠道 | 只能以新的追加记录表达（尚未批准） |
| `complained` | 供应商 / 收件人 | 收件人把消息标记为垃圾邮件 | 同上 |
| `hard_bounced` | 供应商 | 地址永久不可达 | 同上 |
| `manual` | `user` | 运营或合规人员手动拉黑 | 同上 |

所有原因在判定上等价：命中即阻止。`source` 只用于审计，不改变判定。

## 5. 与相邻卡片的边界

### CF-060 — 策略引擎

- 本卡不修改 CF-060 已有的三张表或 `evaluate_send_permission` 语义。
- 发送路径必须先查抑制、再调用策略引擎；抑制命中时不得调用发送。
- 反向也成立：策略引擎拒绝时，即使没有抑制记录也不能发送。
- `SuppressionGate` 只是把两个布尔结果组合起来的小工具，供 CF-064 使用；
  它不包含任何默认放行分支。

### CF-064 — 发送时门禁

- CF-064 负责编排「抑制检查 + 证据读取 + 策略判定 + 发送」。
- 本卡提供的 `is_suppressed` 必须在每次发送前即时调用，不能缓存后复用。
- 本卡不提供 HTTP 端点，也不构造退订 URL。

### CF-108 — 供应商 webhook 与退订处理

- CF-108 负责接收供应商事件、校验签名、把事件转换为
  `append_suppression` 调用。
- 本卡只保证存储与判定原语正确；webhook 的输入校验、重放窗口与幂等键
  属于 CF-108。
- 退订令牌的明文生成与投递文案也由 CF-108（或邮件模板）负责，本卡只
  返回一次明文并保存哈希。

## 6. 验收测试对照

| 验收标准 | 测试 |
|---|---|
| 删除线索后抑制仍生效 | `test_suppression_survives_lead_and_contact_deletion` |
| UPDATE / DELETE 被触发器拒绝 | `test_suppression_history_cannot_be_rewritten` |
| 令牌不可伪造 / 不可跨租户 / 过期失效 / 重放拒绝 | `test_forged_token_is_rejected`、`test_token_cannot_cross_tenants`、`test_expired_token_is_rejected`、`test_consume_marks_the_token_and_rejects_replay` |
| 多次抑制取最新且历史保留 | `test_latest_suppression_wins_and_history_is_kept` |
| 抑制与策略是两道独立关卡 | `test_suppression_and_policy_are_independent_gates`、`test_suppression_gate_and_policy_gate_are_independent` |
| 迁移往返与 `alembic check` | 0021 迁移，本地已执行 upgrade/downgrade/upgrade 与 `alembic check` |

纯函数分支另见 `backend/communication/tests/test_suppression_policy.py`。
