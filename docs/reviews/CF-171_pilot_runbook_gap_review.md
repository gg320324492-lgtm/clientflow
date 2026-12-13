# CF-171 · Pilot runbook 走查与缺口清单（只读验收）

- **卡:** CF-171（只读验收）
- **对象:** `docs/runbooks/pilot-onboarding.md`（1175 行，§1–§10 + Acceptance checklist）
- **基准:** worktree `claude/stoic-tereshkova-4e323b` @ `05db84c`（CF-167 已合并；CF-168 营业时间已合入 main 并同步到本次核对）
- **方法:** 通读 runbook 全文，逐条对照 `apps/api/routers/`、`backend/identity/authorization/permissions.py`、`apps/web/src/app/(workspace)/settings/` 与 `leads/` 的当前实现；未改动 runbook 与代码。
- **结论速览:** runbook 对 CF-152/154/156/158/159/160/161/162/163/164/165/166/167 的正文覆盖是完整的——每一项都能在 §2、§4、§5.5、§8 找到准确描述；主要问题集中在三处：① §9/§10 的「已知限制」条目没有随新卡更新，仍宣称「没有成员管理 API」「Webhook 端点无 UI」，与正文自相矛盾；② Acceptance checklist 没有为任何一项新能力提供验收条目，且其中一条与 §10.2 正文矛盾；③ worker/scheduler 命令示例没有说明在 Compose 下需在容器内执行。

---

## 1. 覆盖矩阵

图例：✅ 已覆盖且准确 · ⚠️ 已覆盖但有局部问题 · ❌ 缺失或过时 · ➖ 本节不涉及

| Runbook 章节 | 对应能力 | 状态 | 说明 |
|---|---|---|---|
| §1 Prerequisites | 环境前置、`/health/ready`、迁移 | ✅ | 与 `infra/compose/docker-compose.staging.yml`、`next.config` rewrites（`/api`、`/auth`、`/health` 均转发）一致。 |
| §2 Tenant and members | 租户/成员模型、SQL 供给 | ⚠️ | SQL 流程与模型（roles、`invited` 状态、first-login 绑定）准确；但开头一句「There is no tenant-creation API or invitation API」与同节内 CF-159 邀请 API 段落矛盾（见 §3.2 过时表述 #1）。 |
| §2 — Team management (CF-158) | `GET/PATCH /api/v1/settings/team` | ✅ | 路径、权限（`team:read`/`team:manage`）、角色/状态枚举、owner 不可改、不能改自己、最后一个 owner 不可暂停——与 `team.py` 全部一致。 |
| §2 — Invitations (CF-159) | `POST /api/v1/settings/team/invitations` | ⚠️ | 行为描述（不发邮件、无 token、邀请人可见、admin 可接受）准确；缺错误码（`member_exists`/`user_disabled`/`invitation_exists`/`owner_role_requires_transfer`）与「邀请也不能授予 owner 角色（422）」的说明。 |
| §2 — Workspace settings (CF-163) | `GET/PATCH /api/v1/settings/workspace` | ⚠️ | 「`slug`/`status`/`locale` 只读、额外字段 422」仍准确；但 runbook 写「accepts only `name` and an IANA `timezone`」——main 上 CF-168（工作区营业时间，#428）已让 PATCH 额外接受 `business_hours`（七个日键，`HH:MM` 的 `open`/`close`，`open` 早于 `close`，可整体为 null），GET 响应也多了 `business_hours`（见 §3.2 #8）。缺「至少一个字段必填」与 `workspace_not_found` 404 的细节（轻微）。 |
| §3 CRM authorization | HighLevel 连接（capabilities/PIT/test/rotate/revoke） | ✅ | 路径、权限、`synthetic: true` 语义、`live_calls_enabled: false`、重叠窗口均与 `highlevel_connections.py` 一致。 |
| §4 Webhook endpoints | 端点生命周期（CF-152 UI、CF-154 投递记录、CF-161 筛选） | ✅ | 创建/鉴权/自检/rotate/revoke、blocker 表、投递记录字段与过滤参数（`processing_state`、`lead_id`、`limit`/`offset`）均与 `webhook_endpoints.py` 一致；UI 覆盖（CF-152/154/161）也已写明。 |
| §5 Email connection | 连接/测试/发件人/发送封锁 | ✅ | `sparkpost`/`mailgun`、`eu`/`us`、`transport_disabled`、`verification_disabled`、DECISION-20261207-02 §9 门控均与实现一致。 |
| §5.5 Follow-up policy (CF-162/CF-164) | `GET/PUT /api/v1/settings/follow-up` | ⚠️ | 读语义（数据库时钟、空策略即封锁）、写语义（append-only、`policy_version_exists` 409、规则作用域按版本唯一）准确；缺 `duplicate_rule_scope` 409、成功返回 `201`（PUT 返回 201 值得点明）、`communication:policy_manage` 仅 Owner 的权限层级在文中已写，无问题。 |
| §6 Test event | 合成投递、投影、自动化启动 | ⚠️ | §6.1/§6.2 与 §8.2 准确；但 §6 引言「What you cannot prove here is that a run reaches a verdict: Qualify fails with node_qualify_extraction_missing」在 `AI_PROVIDER=mock`（local）下不成立——§6.2、§8.3、§10.1 自己都说明 mock 下链路可端到端到 verdict。引言与后文不一致（见 §3.2 #6）。 |
| §7 Emergency pause | `/api/v1/settings/outbound/emergency-pause` | ✅ | 路径、`settings:manage`、reason 必填、暂停/恢复语义均与 `outbound_pause.py` 一致。 |
| §8.1–§8.7 | 故障排查（端点就绪、线索缺失、复核队列、发送拒绝、401/403、卡住 run） | ✅ | 与 `review_queue.py`、`onboarding.py`、worker `stuck-runs` 退出码等一致。 |
| §8.8 抽取重试 (CF-156) | worker `extract-retry` + `POST /api/v1/leads/{id}/qualification/retry` | ✅ | 路径、权限 `operation:retry`、202、`no_failed_extraction_job`/`extraction_result_exists` 409、详情页「重试资格评估」按钮（`lead-qualification-retry.tsx` 仅在 `error` 态且具备权限时渲染）均一致。 |
| §8.9 负责人 (CF-160) + 批量指派 (CF-167) | `PATCH .../assignment`、`POST /api/v1/leads/bulk-assignment`、inbox `assigned_to` 筛选 | ⚠️ | 行为描述（同租户 active 成员、重复指派 no-op、批量 1–100 全成功或全回滚、`lead_not_found` 404、响应 `requested`/`changed`）与 `leads.py`/`backend/leads/assignment.py` 一致；缺 `assignee_not_found` 404、`assignee_inactive` 422 两个错误码。 |
| §8.10 资格规则视图 (CF-165) | `GET /api/v1/settings/qualification` | ✅ | 只读、`settings:read`、「无写端点，改策略需新注册版本+部署」——与 `qualification_settings.py` 一致。 |
| §8.11 备注 (CF-166) | `POST /api/v1/leads/{lead_id}/notes` | ⚠️ | 行为（1–500 字符、append-only、`note` 活动、脱敏）与 `leads.py`/`backend/leads/notes.py` 一致；缺错误码 `invalid_note` 422、`lead_not_found` 404。 |
| §9 Data export and deletion | 导出/删除现状、保留机制（OD-05a–e） | ⚠️ | 保留机制与 `retention_maintenance_run` 排查 SQL 准确；但「`tenant.py` exposes only /auth/tenant, /auth/permissions and /auth/tenant/memberships」漏掉了 `POST /auth/tenant`（§2 自己引用了它）。 |
| §10 Known limitations | 9 条产品缺口 | ❌ | 第 5 条（无成员管理 API）与第 6 条（Webhook 端点无 UI）已过时，与 §2/§4 正文矛盾（见 §3.2 #3、#4）；其余条目仍准确。 |
| Acceptance checklist | 交接验收 | ❌ | 未覆盖任何一项新能力（见 §4）；「Limitations acknowledged」第 2 条与 §10.2 正文矛盾（见 §3.2 #5）。 |

新能力出现情况小结（brief 点名的 13 张卡）：

| 卡 | 能力 | 在 runbook 中的位置 | 判定 |
|---|---|---|---|
| CF-152 | Webhook 端点设置页 | §4 引言 + checklist「Webhook endpoint」 | ✅ |
| CF-154 | 投递记录面板 | §4.4 | ✅ |
| CF-156 | 抽取重试（API + 按钮） | §8.8 | ✅ |
| CF-158 | 团队管理 API + 页面 | §2 | ✅ |
| CF-159 | 邀请 API + 页面 | §2 | ✅（有错误码缺口） |
| CF-160 | 负责人指派 + inbox 筛选 | §8.9 | ✅ |
| CF-161 | 投递记录按状态筛选 | §4.4 | ✅ |
| CF-162 | 跟进策略只读视图 | §5.5 | ✅ |
| CF-163 | 工作区 name/timezone | §2 | ✅ |
| CF-164 | 跟进策略版本创建（PUT） | §5.5 | ✅ |
| CF-165 | 资格规则只读设置页 | §8.10 | ✅ |
| CF-166 | 线索备注 | §8.11 | ✅ |
| CF-167 | 收件箱批量指派 | §8.9 | ✅ |
| CF-168 | 工作区营业时间（合入 main 后新出现） | 未出现 | ❌ |

没有发现「not implemented / no API」式的过时否定残留指向这批新能力——问题只在 §9/§10 的限制条目与 checklist（见下）。

## 2. 缺口列表（建议补充的内容）

以下均为「正文已覆盖但不够支撑操作/验收」的缺口，供后续文档卡修复：

1. **§2 邀请段缺错误码与 owner 拒绝说明。** `POST /api/v1/settings/team/invitations` 会返回：`422 owner_role_requires_transfer`（role 为 owner）、`409 member_exists`（成员已存在）、`409 user_disabled`（用户已停用）、`409 invitation_exists`（并发冲突）。runbook 只写了「takes {email, display_name?, role}」，建议补一行错误码表，并明确「邀请同样不能授予 owner 角色」。
2. **§2 团队 PATCH 段缺错误码。** 代码返回 `409 cannot_modify_self`、`409 owner_role_immutable`、`409 last_owner`、`404 membership_not_found`、`422 invalid_status`。runbook 用散文描述了这些规则，但排障时需要能对上 code。
3. **§2 工作区 PATCH 段缺「至少一个字段必填」。** `UpdateWorkspaceRequest` 在 name 与 timezone 同时缺省时 422；另外 `name` 限 1–200 字符、timezone 限 64 字符且须匹配 IANA 形状。
4. **§5.5 跟进策略写段缺 `duplicate_rule_scope` 409 与 201 状态码。** 重复作用域是独立的 409 code；且 PUT 成功返回的是 `201 Created`（append-only 语义），操作者按惯例预期 200，值得点明。
5. **§8.9 批量指派缺 `assignee_not_found` 404 与 `assignee_inactive` 422。** 这两个是批量路径与单个路径共用的错误，排障清单应列出。
6. **§8.11 备注段缺 `invalid_note` 422 / `lead_not_found` 404。** 详情页表单（`lead-note-form.tsx`）正是按这两个 code 显示中文提示，runbook 与产品行为对齐会更容易排障。
7. **worker/scheduler 命令的执行环境未说明（影响所有 bash 示例的可执行性）。** §8.7、§8.8、§9 的 `python -m apps.worker.main ...` 与 `python -m apps.scheduler.main run-once` 在 Compose 部署下必须在容器内执行，例如 `docker compose -f infra/compose/docker-compose.staging.yml exec worker python -m apps.worker.main stuck-runs`（staging compose 中 worker/scheduler 服务的 command 已内置 `apps.worker.main --forever`，一次性命令需另起 exec）。runbook 目前没有任何一处提到 `docker compose exec`，宿主机直接执行会因缺少数据库连接配置而失败。
8. **`$CSRF` 的获取方式没有给出可复制的命令。** 引言说「a CSRF value in `$CSRF`」，但全文没有展示如何从 `cf_csrf` cookie 提取它（一行 `grep`/`awk` 即可），第一次照做的操作者会卡在这里。

## 3. 过时表述清单（原文 → 应改为）

1. **§2 开头（第 71 行）**
   > **There is no tenant-creation API or invitation API.**
   
   应改为：没有**租户创建** API；**成员邀请已有 API（CF-159）**，见下文。同节第 134–140 行的邀请 API 段落与这句话直接矛盾。租户创建与所有权转移仍是 SQL/专门流程，这部分表述可保留。

2. **§9（第 822–823 行）**
   > `apps/api/routers/tenant.py` exposes only `/auth/tenant`, `/auth/permissions` and `/auth/tenant/memberships`, none of which deletes data.
   
   应改为：列出四个路由，补上 `POST /auth/tenant`（选择已有 membership）。结论「没有删除数据的路由」不变。

3. **§10 第 5 条（第 1077–1079 行）**
   > **There is no tenant or member management API.** Provisioning, invitations and removal are direct SQL (section 2).
   
   应改为：成员管理与邀请已有 API（CF-158/159，§2）；仍需 SQL 的是**租户创建**与**新用户的初始供给之外的场景**（如移除成员仍无 API——当前代码确实没有 DELETE 成员端点）。建议改写为「租户创建与成员移除仍是数据库操作」。

4. **§10 第 6 条（第 1080–1081 行）**
   > **Webhook endpoint lifecycle has no UI.** It is API-only (section 4).
   
   应改为：自 CF-152 起 `/settings` 提供完整生命周期 UI（§4 引言自己也这么说）。此条要么删除，要么改为剩余无 UI 的能力清单。

5. **Acceptance checklist「Limitations acknowledged」第 2 条（第 1171–1172 行）**
   > The customer has been told inbound leads do not reach the inbox (section 10.2).
   
   与 §10.2 正文（「so the lead is visible in the inbox」，CF-127 起）矛盾，也与 §6.2、§8.2 矛盾。应改为告知「没有 email/phone 的入站事件每次都会新建联系人（§10.9）」或直接删除此条。

6. **§6 引言（第 531–533 行）**
   > What you cannot prove here is that a run reaches a verdict: `Qualify` fails with `node_qualify_extraction_missing` until something produces extraction rows, and `CRMUpsert` / `SendEmail` have no executor.
   
   在 `AI_PROVIDER=mock`（local/test/ci）下，CF-147 会随投递入队抽取作业，mock 提供方产出抽取结果，`Qualify` 能到 verdict——§6.2、§8.3、§10.1 均如此陈述。引言应加上「在配置了 provider（或本地 mock）时 verdict 可以端到端验证；未配置 provider 时才停在 `node_qualify_extraction_missing`」。后半句 `CRMUpsert`/`SendEmail` 无 executor 仍然准确。

7. **（轻微）§2 第 71 行同句后半**
   > Existing memberships can be listed and have their role or status changed through the settings team API (CF-158); adding a new person is still a database operation until the invitation flow exists.
   
   「until the invitation flow exists」已过时——邀请流程已存在（CF-159）。应改为「adding a new person now goes through the invitation API (CF-159)」。

8. **§2 工作区设置段（第 142–147 行）— CF-168 之后又添一条**
   > `PATCH /api/v1/settings/workspace` (`workspace:manage`, Owner) accepts only `name` and an IANA `timezone`; `slug`, `status` and `locale` are read-only and extra fields are a `422`.
   
   main 上 CF-168（#428）已让 PATCH 额外接受可选的 `business_hours`（七个日键 `monday`–`sunday`，每键为 null 或 `{open, close}` 的 24 小时 `HH:MM`，`open` 必须早于 `close`），GET 响应也新增 `business_hours` 字段。`slug`/`status`/`locale` 只读的部分仍然正确。应改为「accepts only `name`, an IANA `timezone` and optional `business_hours`（CF-168）」。

## 4. Acceptance checklist 缺口

brief 点名的验收清单覆盖要求逐项核对：**全部缺失**。checklist 现有分组为 Prerequisites / Tenant and members / CRM / Webhook endpoint / Email / Test event / Emergency pause / Limitations acknowledged，其中只有「Webhook endpoint」组顺带提到了 CF-152 UI。建议为以下能力各加一组或并入现有组：

- **团队邀请（CF-159）**：邀请创建成功（201，`invited` 状态）、被邀请人以同邮箱首次登录后绑定并转 `active`。
- **工作区设置（CF-163/168）**：owner 修改 `name`/`timezone`（及营业时间 `business_hours`）成功；`slug`/`status`/`locale` 尝试修改被 422 拒绝。
- **跟进策略读写（CF-162/164）**：owner 创建首个策略版本（201）后 `GET` 返回生效版本；重复版本号 409。
- **资格规则视图（CF-165）**：`GET /api/v1/settings/qualification` 与 `/settings/qualification` 页面显示一致。
- **负责人指派与批量指派（CF-160/167）**：单线索指派产生 `assigned` 活动；批量指派 `requested`/`changed` 数目正确；跨租户/缺失线索整批 404 回滚。
- **备注（CF-166）**：备注写入成功并出现在时间线；空/超长备注 422 `invalid_note`。
- **抽取重试（CF-156）**：`error` 态线索按钮可见、重试返回 202、无失败作业时 409 `no_failed_extraction_job`。
- **投递记录与筛选（CF-154/161）**：端点面板可见投递记录，`processing_state` 筛选生效。

另外「Limitations acknowledged」组只引用 §10.1–§10.4，而 §10 现有 9 条——修复过时条目后应让清单与 §10 对齐（至少覆盖 §10.9 重复联系人这一条，它是 pilot 期间最可能被当成故障上报的现象）。

## 5. 命令可执行性核对（本机 Docker Compose，无外部供应商）

| 示例 | 能否在本机 Compose 执行 | 备注 |
|---|---|---|
| `curl ${BASE}/health/ready`（`${BASE}=http://localhost:3000`） | ✅ | web 代理转发 `/health`、`/api`、`/auth`（`next.config` rewrites）；localhost/127.0.0.1 主机名一致性的提醒准确。 |
| 全部 `/api/...` curl 示例（含 CSRF 头） | ✅ | 同上；CSRF 提取命令缺失（见 §2 缺口 8），但不影响可执行性本身。 |
| `psql` 供给租户的 SQL | ⚠️ | SQL 本身与模型一致；runbook 未说明如何连接 Compose 里的 PostgreSQL（`docker compose exec postgres psql` 或端口映射），首次照做需自行摸索。 |
| `python -m apps.worker.main stuck-runs / extract-retry / soft-delete / purge` | ⚠️ 需容器内执行 | 见 §2 缺口 7：应写明 `docker compose ... exec worker python -m ...`。逻辑、参数与退出码描述均与 `apps/worker/main.py` 一致。 |
| `python -m apps.scheduler.main run-once` | ⚠️ 需容器内执行 | 同上；`--forever --interval-seconds 30` 的描述与 staging compose 的 scheduler command 一致。 |
| 真实邮件发送、发件人验证、HighLevel 活调用、真实 WorkOS 登录、TLS 证书 | 标注一致，需真实环境 | runbook 已明确这些是刻意缺口（`transport_disabled`、`verification_disabled`、`synthetic: true`、OD-17），无需在本机验证。 |

## 6. 结论

- **正文覆盖：** brief 点名的 13 张卡全部已被 runbook 准确覆盖，路径/权限/状态码抽查与当前实现一致，未发现指向这批能力的过时「未实现」表述；唯一的新缺口是合入 main 的 CF-168（工作区营业时间）尚未出现在 runbook 中。
- **必须修的（建议下一张文档卡）：** §10 第 5、6 条与 checklist「Limitations acknowledged」第 2 条（三处与正文矛盾的过时表述）、§2 开头与 §6 引言的两处内部矛盾。
- **建议补的：** §2 缺口中的错误码表、worker/scheduler 命令的 Compose 执行方式、checklist 的新能力验收项。
- 本报告为只读产出，未改动 runbook 与任何代码。
