# CF-208 真实产品路由租户隔离矩阵

本文件记录 RC2 K-7 的关闭证据：在真实 `create_app` 依赖栈与 PostgreSQL 之上，
用 Tenant A 会话访问 Tenant B 资源的跨租户矩阵，以及带路径参数路由的覆盖台账。

## 范围

- 入口：`tests/test_tenant_isolation_real_routes.py`（真实依赖栈，不使用合成 widget 模块）。
- 会话：同一测试用户同时在 Tenant A / Tenant B 拥有 OWNER 成员关系，登录后将活动会话
  显式切换到 Tenant A（`POST /auth/tenant`）。使用 OWNER 是为了确保任何权限拒绝都不会
  掩盖租户范围的缺陷。
- 数据：Tenant B 直接写入真实 PostgreSQL 表：Contact、Lead、LeadActivityEvent、
  LeadExtractionResult、LeadRoutingDecision、WorkflowDefinition/Version、WorkflowRun、
  WorkflowStepRun、ExternalOperation、ActionProposal、CrmContactRecord、WebhookEndpoint、
  HighLevelConnection、EmailConnection/SenderIdentity、DsrRequest、Membership。
- 合成数据仅用于测试，不含真实个人信息。

## 方法

1. **按 ID 的对象路由**：用 Tenant B 的标识发起请求，断言返回 `404`；
   对代表路由（线索详情）额外断言 Tenant B 标识与随机不存在标识的 `code` 完全相同，
   不泄露对象存在性。
2. **状态变更**：取消/重试/重试提案/评审/对账预览/暂停/恢复/轮转/撤销/验证/DSR 处理等
   写路由全部返回 `404`，并回查数据库确认 Tenant B 的行状态未改变
   （例如 Run 仍为 `queued`、ActionProposal 仍为 `proposed`、成员角色仍为 `owner`）。
3. **列表 / 搜索 / 导出**：`/leads`、`/runs`、`/activity/runs`、`/operations`、
   `/dsr-requests`、`/webhook-endpoints`、HighLevel/Email 连接列表、CRM 联系人记录
   均不包含 Tenant B 的行；DSR 导出与 CRM 映射查询对 Tenant B 对象隐藏。
4. **路由台账**：测试从实时 OpenAPI schema 枚举所有含 `{...}` 路径参数的产品路由，
   与 `MATRIX_COVERED`、`EXISTING_COVERED`、`EXEMPT` 三张集合比对；新增参数化路由
   未登记时测试失败，并提示需要补隔离用例或在 `EXEMPT` 写明原因。

## 覆盖清单（59 条带路径参数路由）

- **矩阵直接覆盖：54 条**（`MATRIX_COVERED`）

| 域 | 路由（方法 + 路径模板） |
| --- | --- |
| 线索 | `GET /api/v1/leads/{lead_id}`、`GET /api/v1/leads/{lead_id}/activity`、`PATCH /api/v1/leads/{lead_id}/assignment`、`GET/POST /api/v1/leads/{lead_id}/followup-stops`、`POST /api/v1/leads/{lead_id}/notes`、`POST /api/v1/leads/{lead_id}/qualification/retry` |
| 评审 | `GET /api/v1/reviews/leads/{lead_id}/history`、`POST /api/v1/reviews/{routing_decision_id}/override` |
| 工作流 | `GET /api/v1/workflows/{workflow_id}`、`GET/POST /api/v1/workflows/{workflow_id}/versions`、`POST /api/v1/workflows/{workflow_id}/versions/validate`、`GET/PUT /api/v1/workflows/{workflow_id}/versions/{version_id}`、`POST .../versions/{version_id}/publish`、`POST .../pause`、`POST .../resume`、`POST .../rollback` |
| 运行 | `GET /api/v1/runs/{run_id}`、`GET .../steps/{step_run_id}`、`GET .../steps/{step_run_id}/candidates`、`POST .../cancel`、`POST .../retry-preview`、`POST .../retry-proposal`、`POST .../retry-proposals/{proposal_id}/cancel`、`POST .../retry`、`POST .../reconcile-preview`、`POST .../review` |
| 活动 | `GET /api/v1/activity/runs/{run_id}`、`GET /api/v1/activity/runs/{run_id}/timeline` |
| 操作账本 | `GET /api/v1/operations/{operation_id}`、`POST /api/v1/operations/{operation_id}/reconcile-preview` |
| 助手提案 | `POST /assistant/action-proposals/{proposal_id}/confirm`、`POST /assistant/action-proposals/{proposal_id}/cancel` |
| DSR | `GET /api/v1/dsr-requests/{request_id}`、`GET .../export`、`POST .../cancel`、`POST .../process` |
| Webhook 端点 | `GET /api/v1/webhook-endpoints/{endpoint_id}/deliveries`、`POST .../rotate-secret`、`POST .../test`、`PATCH .../workflow-binding`、`POST .../revoke` |
| 集成连接 | `GET /api/v1/integrations/highlevel/connections/{connection_id}`、`POST .../test`、`POST .../rotate`、`POST .../revoke`；`POST /api/v1/integrations/email/connections/{connection_id}/rotate`、`POST .../senders`、`POST .../test`、`POST /api/v1/integrations/email/senders/{sender_id}/verify` |
| CRM 映射 | `GET /api/v1/integrations/crm/contacts/{contact_id}/mappings` |
| 团队 | `PATCH /api/v1/settings/team/{membership_id}` |

- **既有套件覆盖：0 条**（`EXISTING_COVERED` 为空；此前逐文件断言保留，不重复计数）。
- **豁免：5 条**（`EXEMPT`，均不是租户拥有资源的按 ID 访问）

| 路由 | 豁免原因 |
| --- | --- |
| `GET /api/v1/unsubscribe/{token}` | 公开退订入口，凭随机 token 能力定位，不依赖会话租户 |
| `POST /api/v1/unsubscribe/{token}` | 公开退订动作，同上 |
| `POST /api/v1/webhooks/email/{provider}` | 公开 provider 投递回调入口（验签） |
| `POST /api/v1/webhooks/inbound/{endpoint_key}` | 公开入站 webhook 入口（端点密钥映射租户） |
| `GET /api/v1/integrations/crm/field-mappings/{version}` | 平台级字段映射目录版本，不归租户所有 |

## 发现的问题

本轮矩阵未发现真实产品路由的跨租户缺陷；全部 54 条覆盖路由在 Tenant A 会话下
对 Tenant B 对象均正确隐藏或拒绝，写尝试未产生副作用。无需修改产品行为。

## 运行

```bash
CLIENTFLOW_TEST_DATABASE_URL="postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5433/clientflow_test2" \
  python -m pytest tests/test_tenant_isolation_real_routes.py -q
```

本机实测：21 passed（PostgreSQL 18，Docker `cf-pg-test`）。
