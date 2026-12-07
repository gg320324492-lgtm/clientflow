# CF-077 — 集成与设置

- **状态：** 已实现
- **日期：** 2026-12-07
- **Issue：** [#45](https://github.com/gg320324492-lgtm/clientflow/issues/45)
- **相关：** [M7 范围决策](../decisions/DECISION-20261207-01-m7-scope.md) · CF-032（GoHighLevel 连接）· CF-118（邮件连接与发件人）· CF-109（CRM 映射）· CF-063（邮件适配器）

## 交付范围

纯前端页面 `/settings`（「集成与设置」），三块内容：

| 区块 | 能力 | 权限 |
|---|---|---|
| CRM 连接 | 列表、创建、轮换、撤销、测试 | 读 `integration:read`；写 `integration:manage` |
| 邮件连接与发件人 | 列表、创建、轮换、测试、登记发件人、验证发件人 | 读 `integration:read`；写 `integration:manage` |
| CRM 字段映射 | 只读展示当前映射与版本，可切换查看其他版本 | 读 `integration:read` |

本卡不修改 `apps/api/`、`backend/`，不解锁真实发送，不改认证（OD-17 仍开放，登录继续用
mock 页）。所有供应商调用都走后端既有端点，后端默认 fail-closed。

## 文件

```text
apps/web/src/app/(workspace)/settings/
  page.tsx                      路由入口（服务端组件）
  integrations-settings.tsx     客户端编排：图例、只读横幅、三个区块
  crm-connections-section.tsx   CRM 连接：加载、创建表单、列表
  crm-connection-card.tsx       单个 CRM 连接卡片：测试、轮换、撤销
  email-connections-section.tsx 邮件连接：加载、创建表单、发件人会话状态
  email-connection-card.tsx     单个邮件连接卡片：测试、轮换、登记与验证发件人
  field-mappings-section.tsx    字段映射：只读表格与版本切换
  integration-format.ts         纯展示逻辑：三态派生、中文标签、时间格式化
  __tests__/                    页面与一次性凭据表单测试
apps/web/src/components/
  connection-status-badge.tsx   连接健康三态徽章与图例
  one-time-credential-form.tsx  一次性凭据表单
  integration-error-notice.tsx  集成页错误提示（含 403 中文文案）
apps/web/src/lib/navigation.ts  新增「设置」导航项
packages/api-client/src/        集成相关类型、路径构造函数与客户端方法
```

## 凭据保护

**不变量：凭据只在创建/轮换请求体里出现一次，保存后页面任何位置都不再出现。**

- 凭据只存在于两处：受控输入框的值，以及提交瞬间的局部变量。
  `OneTimeCredentialForm` 在发起请求**之前**就清空表单状态，因此无论请求成功、失败还是
  被 403 拒绝，输入框都已经为空。
- 前端校验不通过时（必填、长度 16–2048、位置 ID 必填）**不提交也不清空**，用户可以修正
  后重试；请求一旦发出就不再保留。
- 输入框是 `type="password"`、`autocomplete="new-password"`、没有 `name`，浏览器不会
  记住它。
- 列表与卡片只渲染后端读模型：GoHighLevel 读模型没有任何令牌字段，邮件连接只显示
  `credential_fingerprint`。
- 测试断言：提交后 `document.body.textContent`、`document.body.innerHTML` 与所有
  `input.value` 都不含凭据字符串；并断言凭据确实出现在请求参数里（证明提交真的发生了）。

## 角色限制与 403

- 权限列表来自服务端 `/auth/permissions`。前端只做一件事：没有 `integration:manage`
  时不渲染写操作按钮，并显示只读横幅。**这不是安全边界。**
- 真正的拒绝由服务端 403 决定。所有错误都经过
  `describeIntegrationError(error, context)`：
  - 写操作 403 → 「没有操作权限：当前工作区角色无权执行此操作，请联系管理员调整权限。」
  - 加载 403 → 「没有访问权限：当前工作区角色无权查看集成设置，请联系管理员调整权限。」
  - 403 不提供「重试」按钮（重试不会改变权限），401 提供「重新登录」，网络错误提供「重试」。
- 403 不会让页面崩溃：三个区块各自加载、各自呈现错误态，某一区块被拒绝不影响其他区块。

## 连接健康三态

| 状态 | 含义 | GoHighLevel 派生 | 邮件连接派生 |
|---|---|---|---|
| 未验证 | 尚未通过连接测试 | `status=active` 且 `health_status` 不是 `healthy` | `status=unverified` |
| 已验证 | 最近一次连接测试通过 | `status=active` 且 `health_status=healthy` | `status=verified` |
| 已禁用 | 连接已撤销或被停用 | `status=revoked` | `status=disabled` |

GoHighLevel 的 `degraded` / `failing` 归入「未验证」（测试未通过），卡片上的「最近测试」
一行会单独写明「降级 / 失败」与错误码，避免把失败的连接显示成已验证。页面顶部有图例解释
三态。加载、空、错误三态复用既有 `async-state.tsx`。

## 导航权限选择：`integration:read`

选择 `integration:read` 而不是 `settings:read`，理由：

1. 页面内容 100% 由 `integration:read` 保护的后端端点提供。导航用同一权限过滤，可以保证
   「入口是否可见」与「内容是否可读」永远一致：不会出现点了入口就 403，也不会出现用户能读
   却看不到入口。
2. 两个权限今天对所有角色都开放（只读权限），行为没有差别；选择的意义在于将来权限矩阵
   调整时不会失配。
3. 前端权限过滤只是展示过滤，安全边界始终在服务端。

将来 `/settings` 若承载非集成类设置（工作区资料、团队等），应改为 `settings:read` 并在
页面内按区块细分。

## api-client 契约

路径与 `apps/api/routers/{highlevel_connections,email_connections,crm_mappings}.py`
逐字一致，路径参数一律 `encodeURIComponent`，查询串只含后端 allowlist 字段且永远没有
`tenant_id`：

```text
GET  /api/v1/integrations/highlevel/capabilities
GET  /api/v1/integrations/highlevel/connections
POST /api/v1/integrations/highlevel/connections
GET  /api/v1/integrations/highlevel/connections/{connection_id}
POST /api/v1/integrations/highlevel/connections/{connection_id}/rotate
POST /api/v1/integrations/highlevel/connections/{connection_id}/revoke
POST /api/v1/integrations/highlevel/connections/{connection_id}/test
GET  /api/v1/integrations/email/connections
POST /api/v1/integrations/email/connections
POST /api/v1/integrations/email/connections/{connection_id}/rotate
POST /api/v1/integrations/email/connections/{connection_id}/test
POST /api/v1/integrations/email/connections/{connection_id}/senders
POST /api/v1/integrations/email/senders/{sender_id}/verify
GET  /api/v1/integrations/crm/contacts/{contact_id}/mappings
GET  /api/v1/integrations/crm/contact-records
GET  /api/v1/integrations/crm/contact-records/by-external-id
GET  /api/v1/integrations/crm/field-mappings
GET  /api/v1/integrations/crm/field-mappings/{version}
```

既有方法的签名没有改动。`buildCrmContactRecordByExternalIdPath` 的两个必填查询参数缺失时
抛 `TypeError`，避免发出注定 422 的请求。

## 测试

- `packages/api-client/src/integrations.test.ts`：路径逐字一致、百分号编码、allowlist 查询
  参数、GET 不带 CSRF 头、写操作带 CSRF 头且凭据只在 JSON 请求体里、403 映射为 `ApiError`。
- `settings/__tests__/integrations-settings.test.tsx`：三区块渲染、三态、加载/空/错误、
  加载 403、写操作 403、凭据不残留（含响应返回前已清空）、Viewer/Operator 无写按钮、
  Admin 的测试与撤销（二次确认）、登记与验证发件人、字段映射只读与版本切换。
- `settings/__tests__/one-time-credential-form.test.tsx`：成功、失败、校验、重复提交与输入框
  属性。
- 导航可见性：`lib/__tests__/navigation.test.ts` 与 `components/__tests__/app-nav.test.tsx`
  已更新，覆盖 `integration:read` 有/无、`settings:read` 不授予入口。

### 变异测试

| 变异 | 改动 | 失败用例 |
|---|---|---|
| (a) 凭据留在表单状态 | 去掉提交时的 `setCredential("")` | 7 / 157（web） |
| (b) 403 被静默吞掉 | `describeIntegrationError` 对 403 返回 `null` | 6 / 157（web） |

两处变异都在确认失败后恢复：两个被改动文件的 SHA-256 与变异前一致，工作区没有残留标记，
恢复后 `pnpm test` 重新全绿。

## 已知限制

- 后端没有发件人列表查询接口（只有登记与验证），因此发件人只在本次会话内保留；页面已如实
  说明。补齐需要后端新增 `GET …/connections/{id}/senders`，不在本卡范围。
- 没有撤销邮件连接的端点，页面不提供该操作。
- 邮件连接状态 `disabled` 目前没有 API 路径可以触发，界面仍按三态如实渲染。
- 页面尚未在真实浏览器中做过视觉走查，只经过 jsdom 测试与生产构建。
