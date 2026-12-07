# CF-118 — 供应商中立的邮件连接与发件人身份配置

- **分支：** `claude/cf-118-email-connection`
- **基线：** `main` (`276ed2b`)
- **前置：** CF-062（供应商选型）、CF-063（email 适配器边界）
- **决策依据：** OD-03（首选 SparkPost）、OD-06（仅欧盟驻留）
- **状态：** 本卡只交付连接/发件人配置 API 与迁移；不解锁真实发送，不发起任何真实网络请求。

## 交付范围

| 文件 | 变更 |
| --- | --- |
| `backend/integrations/email/connection/__init__.py` | 新包导出 |
| `backend/integrations/email/connection/models.py` | `email_connection`、`email_sender_identity` 模型 |
| `backend/integrations/email/connection/secrets.py` | 凭据校验、SHA-256 摘要、指纹、SecretBox 构造 |
| `backend/integrations/email/connection/repository.py` | 租户作用域仓储协议与 SQL 实现 |
| `backend/integrations/email/connection/service.py` | 生命周期、探测、验证、发送就绪门禁 |
| `backend/shared/database/migrations/versions/20261207_0022_email_connection.py` | 新迁移，`down_revision=0021_communication_suppression` |
| `backend/shared/database/migrations/env.py` | 注册新模型（一行 import，`alembic check` 必需） |
| `apps/api/routers/email_connections.py` | 6 个租户作用域端点 |
| `apps/api/main.py` | 注册 router、异常处理器与凭据密文构造 |
| `apps/api/tests/__init__.py`、`apps/api/tests/test_email_connections.py` | 路由契约、权限与凭据外泄测试 |
| `backend/integrations/tests/test_email_connection_service.py` | 生命周期与不变量测试 |
| `pyproject.toml` | `testpaths` 追加 `apps/api/tests`（否则新路由测试不会被 `pytest -q` 收集） |

禁止修改的目录/文件均未触碰：`backend/communication/`、`apps/web/`、`packages/`、
`backend/integrations/email/{ports,dto,errors}.py`、`sparkpost/*`、`fake/*`。

## 数据模型

### `email_connection`

- `tenant_id`：租户作用域；`(tenant_id, provider, region)` 唯一。
- `provider`：`sparkpost` / `mailgun`（CHECK）。
- `region`：`eu` / `us`，列 `NOT NULL`、数据库默认 `'eu'`；API 省略时显式写入 `eu`。
  US 只能被显式请求，永远不会成为默认。
- `status`：`unverified` / `verified` / `disabled`，新连接固定 `unverified`。
- `credential_digest`：SHA-256 十六进制摘要，用于指纹与轮换比较。
- `credential_ciphertext`：AES-256-GCM 密文；明文只在 create/rotate 的请求内出现一次。
- `last_tested_at`、`last_test_error_code`：只保存中性错误码。
- `created_at`、`updated_at`。

另有 `(id, tenant_id)` 唯一约束，供发件人表的租户感知复合外键引用。

### `email_sender_identity`

- `tenant_id` + `connection_id`：复合外键指向 `email_connection(id, tenant_id)`，
  跨租户连接 id 无法挂载；连接删除时级联删除。
- `(tenant_id, from_address)` 唯一；地址在服务层 trim + casefold 后存储。
- `from_name`、`reply_to`、`domain`：`domain` 必须与发件地址域名一致。
- `verification_status`：`unverified` / `verified` / `failed`，新发件人固定 `unverified`。
- CHECK 保证 `verified` 必有 `verified_at`，其余状态必须为 NULL。
- `last_verification_error_code`：只保存中性错误码。

## API

所有端点从服务端 `TenantContext` 派生租户；请求体禁止 `tenant_id`（`extra="forbid"`）。

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| `POST /api/v1/integrations/email/connections` | `integration:manage` | 创建连接，凭据只在此接受一次，返回指纹与元数据（201） |
| `GET /api/v1/integrations/email/connections` | `integration:read` | 列出连接；响应模型没有密文/摘要字段 |
| `POST /api/v1/integrations/email/connections/{id}/rotate` | `integration:manage` | 轮换凭据；状态重置为 `unverified`，旧指纹立即失效 |
| `POST /api/v1/integrations/email/connections/{id}/test` | `integration:manage` | 通过注入的 transport 探测；默认实现拒绝外呼 |
| `POST /api/v1/integrations/email/connections/{id}/senders` | `integration:manage` | 登记发件人，初始 `unverified`（201） |
| `POST /api/v1/integrations/email/senders/{id}/verify` | `integration:manage` | 通过注入的 verifier 验证；默认拒绝 |

响应只含 `credential_fingerprint`（SHA-256 摘要前 12 位）与元数据。连接探测/发件人
验证的失败结果是 200 响应内的 `failed`/`unverified` 状态与中性错误码，不是供应商错误体；
默认端口返回 `transport_disabled` / `verification_disabled`。

## 关键不变量

1. **凭据不外泄**：读模型不存在密文/摘要字段；路由测试断言整个响应 JSON 字符串不包含
   明文凭据或密文。轮换后摘要被覆盖，旧指纹不再匹配。
2. **默认未验证**：新连接与新发件人均为 `unverified`；`disabled` 连接拒绝轮换、测试、
   登记与验证。
3. **发送就绪门禁**：`EmailConnectionService.send_readiness` 要求连接 `verified`
   且发件人 `verified`；`find_sendable_sender(tenant_id, from_address)` 在任一条件不满足、
   地址非法或跨租户时返回 `None`。这是未来 CF-064 发送路径必须使用的入口。
4. **租户隔离**：仓储所有查询都带 `tenant_id`；其他租户的对象表现为 404。
5. **失败关闭**：默认 transport/verifier 不发起任何外呼；中性错误码经过白名单清洗，
   供应商响应体、URL 等无法进入数据库或响应。
6. **迁移双向一致**：模型与迁移的列、索引、唯一约束、CHECK 完全对齐；`alembic check` 无差异。

## 验证记录

```text
uv run ruff format --check .     -> 442 files already formatted
uv run ruff check .              -> All checks passed!
uv run mypy apps backend         -> Success: no issues found in 265 source files
uv run pytest -q                 -> 989 passed in 126.82s
```

迁移往返（一次性数据库 `clientflow_cf118_verify`，验证后已 DROP）：

```text
upgrade head      -> 0001 ... 0022_email_connection
alembic check     -> No new upgrade operations detected.
downgrade base    -> 0022 ... 0001_baseline
upgrade head      -> 0001 ... 0022_email_connection
DROP DATABASE     -> DROPPED
```

新增测试：24 个（服务 15、路由 9）。

变异测试：临时给 `EmailConnectionItem` 增加 `credential_ciphertext` 并映射真实密文，
`uv run pytest -q apps/api/tests/test_email_connections.py` 有 3 个用例失败
（`create`、`list+rotate`、`test` 三条响应均命中凭据外泄断言）。移除变异的字段与映射后，
同一文件 9 个用例全部通过，`grep credential_ciphertext` 确认路由无残留引用。

## 风险与未决

- **加密用途复用**：凭据密文复用共享 `PURPOSE_INTEGRATION_TOKEN`，与 CRM 连接令牌同一
  派生用途。若要严格域分离，需要在 `backend/shared/security/secret_box.py` 增加
  `email-connection-credential` 用途；本卡为遵守文件范围未改共享模块。
- **发件人验证不要求连接已 verified**：验证结果可以先行记录，但 `send_ready` 仍为
  false；发送门禁以 `find_sendable_sender` 为准。
- **US 区域**：模型允许显式 `us`，但 OD-06 仅允许欧盟驻留；在真实部署接入选型前，
  创建 US 连接应继续由运营流程阻止（本卡未加硬限制）。
- **真实发送**：本卡不解锁；transport/verifier 的真实实现与 CF-064 发送路径另行批准。
- **测试环境说明**：共享本地 PostgreSQL 上的全套测试会与并行会话的 schema
  drop/create 相互干扰；最终全套结果以串行、无并行会话时段的重跑为准。