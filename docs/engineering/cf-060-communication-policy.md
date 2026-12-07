# CF-060 — 通信策略模型与许可证据

- **Issue:** [#32](https://github.com/gg320324492-lgtm/clientflow/issues/32)
- **Milestone:** M6 — Safe Communication
- **状态:** 实现完成，等待评审
- **依据决策:** [DECISION-20261207-02（OD-03）](../decisions/DECISION-20261207-02-od03-email-provider.md)、
  [DECISION-20261207-03（OD-06 / OD-10）](../decisions/DECISION-20261207-03-od06-od10-communication-policy.md)

## 1. 目标与本卡边界

本卡建立 M6 的判定基础：用声明式、可版本化的规则回答「某条消息现在是否允许
发送」，并保证**未知的营销资格一律阻止自动发送**。

本卡明确不做：

| 能力 | 归属 |
|---|---|
| 抑制名单、退订、黑名单 | CF-061 |
| 发送时门禁（组合证据、策略、抑制结果） | CF-064 |
| 邮件适配器与实际发送 | CF-063 |
| 权限证据的采集 UI / 导入 | CF-107 |
| 前端展示 | 后续卡片 |

因此本包只包含：三张存储表、一个纯函数策略引擎、追加式写入服务，以及一组
只读查询辅助函数。

## 2. 已批准的决策如何落到表结构

### OD-06 — EU-only 数据驻留

- 表结构不引入任何非欧盟存储或第三方读取路径；数据留在部署区域的
  PostgreSQL。
- 司法管辖区是规则的一等字段。没有匹配规则的管辖区一律阻止发送，不会
  「默认允许」。
- 首期不引入 tzdata 依赖（Windows 测试环境没有 IANA 数据库）。规则同时保存
  `timezone_name`（审计说明，如 `Europe/Berlin`）与
  `local_utc_offset_minutes`（实际判定用的固定偏移）。DST 切换必须通过新的
  策略版本显式更新偏移，历史版本保持不变。

### OD-10 — 线索跟进属于营销 / 外联

- `message_purpose` 只有 `marketing` 与 `transactional` 两个值。
- 首期**只有 `marketing` 能进入发送路径**；`transactional` 会被策略引擎以
  `purpose_not_in_send_path` 阻止，直到 Owner 另行批准事务性规则。
- 缺少证据、证据为 `unknown`、证据已撤销，全部阻止。引擎没有「默认放行」
  分支。

## 3. 数据模型

所有表带 `tenant_id`。跨租户引用由复合外键在数据库层拒绝。

### 3.1 `communication_permission_evidence`（append-only）

一条不可改写的许可证据。

| 列 | 含义 |
|---|---|
| `recipient_identifier` | 规范化收件人标识（例如小写邮箱）；仅用于检索，不得出现在日志/错误/API 响应 |
| `channel` | 首期固定 `email` |
| `message_purpose` | `marketing` / `transactional` |
| `status` | `granted` / `revoked` / `unknown` |
| `source` | `user` / `import` / `provider` / `system` |
| `captured_at` | 证据采集时刻（带时区） |
| `evidence_ref` | 指向外部证据系统的不透明引用，不得包含原文 |
| `policy_version` | 采集时依据的策略版本，用于审计 |
| `created_at` | 行写入时刻 |

撤销 = 追加一条 `status='revoked'` 的新行。表中没有 `updated_at`。

### 3.2 `communication_policy_version`（append-only）

| 列 | 含义 |
|---|---|
| `policy_version` | 租户内唯一的版本号 |
| `rules_hash` | 规范化规则 JSON 的 SHA-256（64 位小写十六进制） |
| `description` | 版本说明 |
| `effective_from` | 生效时间（带时区） |
| `created_by_membership_id` | 创建者；必须属于同一租户 |
| `created_at` | 写入时刻 |

版本写入后不可改写。规则变更必须产生新版本；`(tenant_id, policy_version)`
唯一约束拒绝重复版本号。

### 3.3 `communication_jurisdiction_rule`

| 列 | 含义 |
|---|---|
| `policy_version` | 与 `tenant_id` 组成复合外键，指向策略版本 |
| `rule_id` | 规则标识（版本内唯一） |
| `jurisdiction` | 国家码或地区码（如 `DE`、`EU`） |
| `channel` / `message_purpose` | 规则作用域 |
| `allowed` | 该作用域是否允许发送 |
| `allowed_start_local_time` / `allowed_end_local_time` | 本地时间窗口；必须同时存在或同时为空 |
| `timezone_name` | 审计用 IANA 名称 |
| `local_utc_offset_minutes` | 判定用固定偏移（-720…840） |
| `frequency_limit_per_window` | 每个窗口允许的条数 |
| `frequency_window_hours` | 窗口长度（小时） |
| `basis_note` | 规则依据说明 |

`(tenant_id, policy_version, jurisdiction, channel, message_purpose)` 唯一：
同一作用域不能有两条互相冲突的规则。

### 3.4 不可改写保证

迁移 `0020_communication_policy` 创建 `communication_reject_mutation()`
触发器函数，并在三张表上安装 `BEFORE UPDATE OR DELETE` 触发器。任何试图
更新或删除历史行的操作都会以 `integrity_constraint_violation` 失败，既不
依赖应用代码，也不依赖 ORM 的约定。

## 4. 纯策略引擎

入口：`backend.communication.policy.evaluate_send_permission`。

输入（`SendPermissionRequest`）：

- `purpose`、`channel`
- `recipient`：`jurisdiction`、`recipient_type`（`consumer` / `business` /
  `unknown`）
- `now`：注入的时间，必须带时区；生产调用方使用
  `backend/shared/database/clock.py` 的 `due_reference` / `lease_deadline`
- `evidence`：该收件人的证据快照集合
- `policy_version`：版本号、规则哈希、生效时间
- `jurisdiction_rules`：当前版本的规则
- `sent_count_in_window`：策略窗口内已发送条数

输出（`SendPermissionDecision`）：`allowed`、结构化原因码元组、
`policy_version`、命中的 `matched_rule_id`。

判定顺序与不变量：

1. `purpose` 不是 `marketing` → 阻止；
2. 渠道不是 `email` → 阻止；
3. `now` 早于 `effective_from` → 阻止；
4. 管辖区未知 → 阻止；
5. 收件人类型未知 → 阻止；
6. 没有相关证据 → 阻止；最新证据为 `unknown` / `revoked` → 阻止；
   最新证据按 `(captured_at, evidence_ref)` 选取，结果与输入顺序无关；
7. 没有匹配的管辖区规则 → 阻止；规则 `allowed=false` → 阻止；
8. 本地时间不在允许窗口内 → 阻止；
9. 窗口内已发送数达到上限 → 阻止。

所有阻止原因都会被收集，而不是短路；`allowed` 为真当且仅当原因列表为空。
引擎不访问数据库、不读系统时钟、不调用模型，因此可以穷举测试。

## 5. 原因码表

| 原因码 | 含义 |
|---|---|
| `purpose_not_in_send_path` | 首期只有 marketing 消息允许进入发送路径 |
| `channel_not_supported` | 渠道不在首期支持范围 |
| `policy_not_effective` | 当前时间早于策略版本生效时间 |
| `jurisdiction_unknown` | 管辖区缺失或未知 |
| `recipient_type_unknown` | 收件人类型未知 |
| `evidence_missing` | 没有该渠道 + 消息目的的许可证据 |
| `evidence_unknown` | 最新证据状态为 unknown |
| `evidence_revoked` | 最新证据已被撤销 |
| `jurisdiction_rule_missing` | 当前版本没有匹配的司法管辖区规则 |
| `jurisdiction_not_allowed` | 规则明确禁止该作用域 |
| `outside_allowed_window` | 本地时间不在允许时段内 |
| `frequency_limit_exceeded` | 窗口内发送数达到上限 |

## 6. 策略版本语义

- 版本号在租户内唯一；重复提交由服务层转换为
  `PolicyVersionConflictError`，数据库唯一约束是最终防线。
- `rules_hash` 由 `canonical_rules_hash` 计算：规则按 `rule_id` 排序后以
  紧凑 JSON 序列化再取 SHA-256，因此声明顺序和空白不影响结果。
- 版本与规则行在同一事务中写入。写入后触发器禁止 UPDATE / DELETE；唯一
  可行的变更是追加新版本。
- `load_active_policy_version` 只返回 `effective_from <= now` 的最新版本；
  没有可用版本时返回 `None`，调用方必须阻止发送，不得回退到硬编码默认值。

## 7. 权限与角色映射

新增两个权限：

| 权限 | 说明 | 角色 |
|---|---|---|
| `communication:read` | 读取策略版本、规则与证据摘要 | Viewer、Operator、Admin、Owner（只读层级） |
| `communication:policy_manage` | 创建新的策略版本 | 仅 Owner（治理能力，与 `policy:manage` 同级） |

角色矩阵是累计的：Viewer ⊂ Operator ⊂ Admin ⊂ Owner。证据写入由后续卡片
（CF-107）定义操作权限，本卡不扩大 Operator 的写能力。

## 8. 与相邻卡片的边界

- **CF-061（抑制服务）**：维护退订、投诉、硬退信等抑制记录。CF-064 必须
  先查抑制结果，再调用本卡的策略引擎；抑制命中时不得发送。本卡不读取也
  不写入抑制表。
- **CF-064（发送时门禁）**：组合「抑制结果 + 本卡证据 + 本卡策略判定 +
  频率计数」形成最终门禁。本卡只提供判定原语与存储，不阻止任何真实发送，
  因为本卡不接触发送路径。
- **CF-107（权限证据）**：负责证据的采集、导入与撤销界面。它只能追加证据；
  数据库触发器保证历史不可改写。
- **CF-063（邮件适配器）**：发送实现。适配器不得自行决定是否允许发送，必须
  消费 CF-064 的判定结果。

## 9. 隐私

- `evidence_ref` 是不透明引用；日志、异常与 API 响应只使用原因码、版本号
  和规则 id，不包含收件人标识或证据原文。
- `PolicyVersionConflictError` 的消息只包含版本号。
- 本包没有 HTTP 端点；读取接口留给后续卡片按权限暴露。

## 10. 验证

在本 worktree 中实际执行：

```text
uv run ruff format --check .        # 通过
uv run ruff check .                 # 通过
uv run mypy apps backend evals      # 通过（247 files）
uv run pytest -q                    # 通过
```

迁移往返在一次性数据库 `clientflow_mig_060` 中验证，验证后立即删除：

```text
alembic upgrade head                # 0020 应用成功
alembic downgrade 0019_lead_review_resolution
                                    # 三张表与触发器函数均被删除
alembic upgrade head                # 再次应用成功
```

触发器在迁移数据库中实测：对 `communication_policy_version` 执行 UPDATE
返回 `communication history is append-only: UPDATE ... is not permitted`。

测试覆盖：

- 纯函数表驱动：证据缺失 / unknown / revoked、管辖区未知、收件人类型未知、
  超出允许时段、跨午夜窗口、超出频率上限、规则缺失、规则禁止、策略未生效、
  全部满足；
- 「未知营销资格阻止发送」的显式验收测试；
- 最新证据胜出且与输入顺序无关；
- 策略版本不可覆盖，只能追加；
- 三张表的 UPDATE / DELETE 被数据库触发器拒绝；
- 规则不能引用另一租户的策略版本。

## 11. 未决问题

- DST 感知窗口需要引入 tzdata 依赖或存储时区偏移更新流程；首期使用显式固定
  偏移，并由版本记录保证可审计。
- `(captured_at, evidence_ref)` 作为最新证据的确定性排序键；如果未来需要
  表达「同一时刻的两条相反证据」，应由 CF-107 在写入前解决，而不是在引擎里
  猜测优先级。
