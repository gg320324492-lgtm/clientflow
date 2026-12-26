# CF-186 · RC2 最终发布评估

- **日期：** 2026年12月13日
- **评审对象：** `origin/main` @ `30568ac`（含 PR #471 / CF-185 与其后的 docs 收尾 PR #472）
- **评审基线：** [`CF-102`](CF-102_security_reliability_rc.md) 的 NO-GO 结论、`docs/plans/roadmap.md` 的 M9 退出条件、[`unblocking-checklist.md`](../engineering/unblocking-checklist.md)
- **性质：** 只读发布审计。除本报告与 `docs/engineering/issue-index.*` 外未修改任何文件；未修改业务代码。
- **结论：** **GO with conditions**（代码可交付、作品集与本机试点演示可验收）。真实部署与生产外发仍为 **NO-GO**，原因是外部前提而非代码缺陷。

> **后续更新（CF-220 复核注记，2026-12-26）：** 本报告是 2026-12-13 的时点快照，正文保留当时的证据与结论。此后：条件 **C1** 已由 CF-188（2026-12-14）在 RC2 SHA 上重跑本机五容器演练关闭（见 [local-staging-rehearsal.md](local-staging-rehearsal.md)）；条件 **C2** 已由 [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md) 关闭——两项依赖审计于 2026-12-14 晋升为必需检查，`main-protection` ruleset 现为九项必需检查；**K-6** 已由 CF-203 接入 informational Trivy `image-scan`；**K-7** 已由 CF-208 关闭；**K-8** 已提供在线红队运行器（CF-204，非 CI 默认）。结项时（CF-220）迁移 head 为 `0042_rate_limit_window`，全量测试收集 1852 项（非集成 1100 / 集成 752），见 [cf-220-closeout-audit.md](../engineering/cf-220-closeout-audit.md)。

---

## 1. 结论摘要

CF-102 给出的八个硬阻塞在 RC2 上全部有可复核证据：

- 七个安全/可靠性阻塞在最新 `main` 上仍然 **clear**，且比 CF-102 时更强：CSRF 已全局强制、邮箱验证已绑定、`__Host-` Cookie 与安全头已上线、认证限流与审计脱敏已落地、webhook 入口已加白名单/限流/请求体上限、发送门已有不可伪造的 `SendPermit` 与 AST 护栏、DSR 与 suppression 加盐重写已闭环。
- 第八个阻塞（备份恢复）在 **本机可重复演练** 范围内为 clear（CF-124），但 **真实 staging 主机** 的备份/恢复仍未验证；这是部署前提，不是代码缺陷。

RC2 的增量风险主要不在产品代码，而在“最后一公里”的部署证据：

1. 最近一次完整的五容器 staging 演练（CF-129）运行于 2026-12-09，早于 CF-114、CF-181…CF-185。RC2 的代码尚未在组合拓扑中重新走一遍。
2. 仓库实际运行九项 CI，但 `main-protection` ruleset 只把其中七项设为必需；两项依赖审计是“运行但不阻断合并”。（后续：2026-12-14 两项依赖审计已晋升为必需检查，ruleset 现为九项，见 `DECISION-20261214-01`。）
3. 真实外发（CF-104）、真实 CRM 决策（CF-115/CF-116）仍被外部条件阻塞；按设计，`SendEmail` 与 `CRMUpsert` 没有执行器，系统在结构上不能向外部发送。

因此：

| 交付层面 | 结论 | 说明 |
| --- | --- | --- |
| 代码可交付性 | **GO** | 全部硬阻塞有证据；质量门通过；迁移可逆 |
| 作品集与本机试点演示 | **GO（附条件 C1）** | 用最新 SHA 重跑本机五容器演练后即可对外演示 |
| 真实部署与生产外发 | **NO-GO** | 缺 staging、OD-03、外部 CRM 决策；属于已知外部前提 |

---

## 2. RC2 身份与环境

| 项目 | 值 |
| --- | --- |
| 仓库 | `gg320324492-lgtm/clientflow` |
| RC2 提交 | `30568ac` (`docs: mark CF-183, CF-184 and CF-185 complete (#472)`) |
| 前置提交 | `4958147`（PR #471 / CF-185）已包含在 `origin/main` |
| 评审分支 | `claude/cf-186-rc2-final-assessment`（从 `origin/main` 拉出） |
| 数据库 | PostgreSQL 18.7，本机容器 `clientflow-postgres-1` |
| 测试库 | `clientflow_test2`（仅用于本次定向与集成验证） |
| 迁移 head | `0041_suppression_erased` |

---

## 3. CF-102 八个硬阻塞逐项复核

| # | 阻塞条件（QA plan §8） | CF-102 | RC2 结论 | 证据 |
| --- | --- | --- | --- | --- |
| 1 | 跨租户数据暴露 | clear | **clear** | 218 个 `tenant` 标记测试、70 个 `authorization` 标记测试；`tests/test_tenant_isolation_matrix.py` 覆盖跨租户读/写/导出、伪造 `tenant_id`、成员切换与会话撤销 |
| 2 | 未授权 CRM 写入或外发 | clear | **clear** | `backend/workflows/runtime/executor.py` 仅注册七个无外部副作用的节点；`CRMUpsert`/`SendEmail` 没有执行器并以 `node_executor_not_implemented` 失败；`backend/communication/delivery/send.py` 的 `SendPermit` 与 `dispatch_email` 是唯一 adapter 入口 |
| 3 | 生效 suppression/退订后仍发送 | clear | **clear** | `backend/communication/delivery/gate.py` fail-closed；suppression 在门内与调用方事务以 `SHARE` 锁串行化；`test_send_gate_race.py`、`test_unsubscribe_endpoint.py` 覆盖 |
| 4 | 盲目重试造成重复外部副作用 | clear | **clear** | CF-125 的 9 个 `reliability` 测试；租约谓词 + 心跳（CF-172）、断链修复（CF-173）、outbox 重驱动（CF-174） |
| 5 | 未确认的 Agent 外部动作 | clear | **clear** | action proposal 的确认与审计路径（CF-081/082）未回退；授权矩阵测试通过 |
| 6 | 密钥入库或进入前端/日志 | clear | **clear** | gitleaks 为必需检查；CF-180 认证审计不含个人数据；CF-183 退订 token 访问日志脱敏；`backend/shared/logging.py:42` 将 `httpx`/`httpcore` 设为静默 logger |
| 7 | 无补偿控制的关键安全漏洞 | clear | **clear** | CSRF 全局强制（`apps/api/dependencies.py:80` + AST 路由护栏）、邮箱验证绑定（`backend/identity/auth/service.py:244`）、`__Host-` Cookie 与安全头（CF-179）、认证限流（CF-180）、webhook 入口加固（CF-183） |
| 8 | 无法从备份恢复必需数据 | clear（流程） | **clear（本机流程）/ unverified（真实主机）** | CF-124 的 [`backup-restore-drill.md`](../runbooks/backup-restore-drill.md) 已在本机组合拓扑通过；真实 staging 主机不存在，生产规模备份未验证 |

### 3.1 关键证据明细

- **阻塞 2 / 发送门：** `test_send_entry_guard.py` 用 AST 解析 `backend/` 与 `apps/` 的全部生产源码，断言 `SendGate` 只在发送入口实例化；运行时测试覆盖伪造 permit、错误 operation key、错误收件人与拒绝决策。9 个测试全部通过。
- **阻塞 6 / 日志：** `backend/shared/logging.py` 的 `QUIET_LOGGERS = ("httpx", "httpcore")` 防止 OAuth `code`/`state` 进入日志；`apps/api/request_context.py` 每次请求写一条 JSON 访问日志并回传 `X-Request-ID`。
- **阻塞 7 / 认证：** `require_csrf` 绑定服务端会话做双提交校验；`test_csrf_enforcement.py::test_every_session_write_route_requires_csrf` 扫描真实路由表，新增写路由漏加 CSRF 会直接失败。未验证邮箱的身份在创建/绑定用户前 fail-closed。
- **阻塞 8 / 恢复：** 演练断言恢复后 `alembic current == heads`、公共表数量与关键表行数一致、`/health/ready` 返回 200，并验证旧的 `|| true` 掩盖失败行为已消失。

---

## 4. CF-102 已知问题（K-1…K-8）状态

| 编号 | CF-102 描述 | RC2 状态 | 证据 / 影响 |
| --- | --- | --- | --- |
| K-1 | 恢复流程从未在 staging 执行 | **本机已关闭；真实主机仍开放** | CF-124 将手工探针变成可重复演练；本机组合拓扑通过 |
| K-2 | `restore-postgres.sh` 用 `\|\| true` 掩盖失败 | **已关闭** | CF-124 修正脚本；演练用错误服务名验证非零退出且不破坏目标库 |
| K-3 | 无故障注入套件，`reliability` marker 为空 | **已关闭** | CF-125 新增 9 个测试，`-m reliability` 收集 9 项 |
| K-4 | 运行时节点执行器缺失 | **按设计收敛** | 已实现 7/9 节点；`CRMUpsert`/`SendEmail` 故意不实现并 fail-closed。启用真实外发前必须补齐 |
| K-5 | 未做真实 staging 冒烟 | **仍开放（外部）** | 无主机、无 DNS/TLS、无真实 IdP 会话 |
| K-6 | 无容器/OS 镜像扫描 | **已接入（CF-203，informational）** | `image-scan` job（Trivy）已加入 `ci-app.yml`，见 `docs/engineering/container-image-scanning.md` |
| K-7 | 租户隔离矩阵使用合成 widget 模块 | **已关闭（CF-208）** | `tests/test_tenant_isolation_real_routes.py` 用真实 `create_app` + PostgreSQL 覆盖 54 条带参数产品路由，另 5 条公开/平台级路由登记豁免，见 [`cf-208-tenant-isolation-real-routes.md`](../engineering/cf-208-tenant-isolation-real-routes.md) |
| K-8 | Prompt-injection 红队为脚本化 | **已提供在线运行器（CF-204，非 CI 默认）** | 已提供在线红队运行器与合成对抗用例（CF-204）；需显式配置模型凭据（`CLIENTFLOW_REDTEAM_MODEL_BASE_URL` / `_API_KEY` / `_MODEL_ID`）才会运行，未在 CI 默认执行 |

---

## 5. M9 退出证据复核

| 退出项 | 证据 | 结论 |
| --- | --- | --- |
| 部署 | [`local-staging-rehearsal.md`](local-staging-rehearsal.md)：五容器从示例 env 启动，迁移作为一次性门禁，`/health/ready` 经 Next.js 代理返回 200 | **通过（2026-12-09）**；已由 CF-188 于 2026-12-14 在 RC2 SHA 重跑通过（条件 C1 关闭） |
| 监控 | `GET /ops/status`（Admin/Owner，只读计数与时间戳，2s `statement_timeout`）；请求 ID 与 JSON 访问日志 | **通过**；`tests/test_ops_status.py` 覆盖权限与只读性 |
| 备份恢复 | CF-124 演练：恢复后迁移版本、表数、关键行数、`/health/ready` 全部一致 | **通过（本机）**；真实主机备份仍为外部前提 |
| 故障注入 | CF-125：数据库中断、worker 在副作用边界被杀、provider webhook 乱序、签名时间戳 300s 边界 | **通过**；9 个 `reliability` 测试 |
| 分层 e2e | [`CF-101`](CF-101_e2e_pilot_scenario.md) 的 pilot 场景 | **通过**；CSRF 变更后 e2e 已同步回显 token |
| 试点手册 | CF-103 初版，CF-171 走查，CF-177 修正 | **通过**；[`pilot-onboarding.md`](../runbooks/pilot-onboarding.md) |
| DSR 与保留 | CF-114 导出/删除工作流；CF-185 purge 加盐重键与退订 token 清理；迁移 0041 | **通过**；DSR 与 retention 的 22 个集成测试通过 |

### 5.1 迁移 0041 复核

`20261214_0041_suppression_erased_rewrite.py` 只放行一种受控 UPDATE：明文地址 → `hmac-sha256:` 加盐哈希、`erased_at` 由 NULL → 时间戳，且其他列不变。其他 UPDATE/DELETE 仍由触发器拒绝。`downgrade()` 删除专用函数并恢复共享的 `communication_reject_mutation()`，因此 CI 的 `upgrade → check → downgrade base → upgrade` 能验证可逆性。

---

## 6. 安全面复评

### 6.1 认证、会话、CSRF 与限流

- **会话与 Cookie：** `__Host-` 前缀只在 `Secure` 且 `Path=/`、无 `Domain` 时应用；`apps/api/settings.py` 在受保护环境强制 `Secure`，避免浏览器静默丢弃 Cookie。
- **CSRF：** 所有会话写路由通过 `require_csrf`；只有 secret/HMAC/token 入口豁免并有书面理由。路由表护栏在新增写路由漏加时失败。
- **邮箱验证：** IdP 身份必须带 `email_verified`，未验证身份不会创建或绑定预置用户。
- **限流：** 登录与回调按 `client_ip + route` 固定窗口限流；超限返回 429 并写审计事件，不泄露账号是否存在。实现为进程内，单实例 pilot 可接受；多副本需共享计数存储（条件 C7）。

### 6.2 Webhook 验签与入口限制

- 处理顺序固定为：provider 白名单 → 限流 → 请求体上限 → 验签 → 幂等写入。未知 provider 返回通用 401 且不读 body；超限返回 413 且发生在 HMAC 计算之前。
- 签名使用恒定时间比较，时间戳绑定进签名，窗口对称；重放由数据库唯一约束持久去重；支持 `secret` + `previous_secret` 双密钥轮换。
- 剩余限制：进程内限流按副本生效；provider → 租户映射仍是单租户，`StaticWebhookConfigResolver` 在构造时拒绝一 provider 多租户，共享部署的限制已写入 runbook。

### 6.3 发送门护栏

- `SendPermit` 只能由 `authorize_send` 铸造，直接构造抛 `SendBypassError`；`dispatch_email` 在运行时校验 permit 来源、决策、operation key 与收件人。
- AST 架构测试禁止 `SendGate` 在发送入口之外实例化；伪造/绕过反例有运行时测试。
- 由于 `SendEmail` 执行器尚不存在，当前没有生产发送路径；这使“绕过”暂时不成立，但也意味着真实外发能力尚未交付（CF-104 外部前提）。

### 6.4 DSR 擦除与 suppression 哈希

- DSR 导出仅含主体与租户内数据；删除走软删除 → 既有 purge 路径，不引入第二条物理删除路径。
- purge 在接触联系人后，对同租户已无引用的地址调用 `rekey_suppressions`，重写为 OD-29 加盐哈希并标记 `erased_at`；发送侧同时匹配明文与加盐形式，因此擦除后仍能命中 suppression。
- 缺少盐时 fail-closed，不执行擦除；purge 同时清理过期退订 token，DSR 删除主体名下 token。
- 迁移 0041 修复了 CF-114 在真实 schema 上被 append-only 触发器阻断的问题。

### 6.5 日志脱敏

- API 与 worker 共享 JSON 日志格式；访问日志记录 `request_id`、方法、路径、状态码与耗时，不记录请求体。
- `httpx`/`httpcore` 被设为静默 logger，避免 OAuth 查询参数进入日志。
- 认证审计记录事件、路由、结果与 `request_id`，不记录邮箱、subject 或 token；退订路径在访问日志中显示为 `/api/v1/unsubscribe/[redacted]`。

---

## 7. 质量门与迁移

### 7.1 CI

PR #471 上九项检查全部通过：

| 检查 | 结果 |
| --- | --- |
| Python — format, lint, types, unit tests | pass |
| Database — migrations and integration tests | pass |
| Web — lint, types, tests, build | pass |
| Dependencies — Python (pip-audit, uv.lock) | pass |
| Dependencies — Web (pnpm audit, pnpm-lock.yaml) | pass |
| Secret scan (gitleaks) | pass |
| Markdown links | pass |
| Specification hashes | pass |
| actionlint | pass |

**发现（M 级，策略而非代码）：** `main-protection` ruleset（id `28853352`）的 `required_status_checks` 只包含七项；两项依赖审计会运行但不阻断合并。`DECISION-20261208-02` 明确“每个 PR job 都成为必需检查”，但新增的审计 job 未被自动提升。需要 owner 决策：把两项依赖审计加入必需检查，或书面接受其建议性质（条件 C2）。（后续：2026-12-14 两项依赖审计已晋升为必需检查，C2 关闭，见 `DECISION-20261214-01`。）

### 7.2 测试规模（`30568ac`；2026-12-13 时点）

| 范围 | 收集数 |
| --- | --- |
| 全量 | **1799** |
| 非集成 | 1084 |
| 集成 | 715 |
| `tenant` 标记 | 218 |
| `authorization` 标记 | 70 |
| `redteam` 标记 | 22 |
| `reliability` 标记 | 9 |

> 结项时（CF-220，2026-12-26）全量收集 **1852** 项：非集成 1100 / 集成 752；标记 tenant 239 / authorization 91 / redteam 22 / reliability 9。

本次动态验证：

- 非集成全量：**1084 passed, 715 deselected**（41.07s）。
- `test_send_entry_guard.py`、`test_csrf_enforcement.py`、`test_security_headers.py`、`test_auth_rate_limit_audit.py`、`test_dsr_unit.py`、`test_auth_service.py`：**48 passed**。
- `tests/test_communication_webhook_ingress.py`：**4 passed**。
- `tests/test_dsr_integration.py`、`tests/test_retention_purge_integration.py`：**22 passed**（数据库 `clientflow_test2`）。

### 7.3 迁移

- head 为 `0041_suppression_erased`。
- CI 的 database job 执行 `alembic upgrade head → alembic check → alembic downgrade base → alembic upgrade head`，覆盖全链路可逆性。
- 0041 的 downgrade 恢复旧触发器函数，不依赖数据回填。

### 7.4 已知低危遗留

| 项 | 影响 | 处置 |
| --- | --- | --- |
| 进程内限流 | 多副本时每个副本独立计数 | 单实例 pilot 可接受；多副本前引入共享存储 |
| 单 provider → 单租户 webhook | 共享部署无法按租户分别接收 | 构造期校验并记录限制；多租户化前需重构 resolver |
| 容器/OS 镜像扫描（K-6） | 已接入（CF-203，informational） | Trivy `image-scan` job 扫描 backend/web 镜像；非必需检查，见 [container-image-scanning.md](../engineering/container-image-scanning.md) |
| 合成租户矩阵（K-7） | 已关闭（CF-208） | 真实产品路由跨租户矩阵 + 路由覆盖台账，见 [`cf-208-tenant-isolation-real-routes.md`](../engineering/cf-208-tenant-isolation-real-routes.md) |
| 脚本化红队（K-8） | 已提供在线红队运行器（CF-204），需显式配置凭据且不在 CI 默认执行 | 上线 AI provider 前后按需配置凭据运行在线红队 |
| 真实外发未启用 | `SendEmail`/`CRMUpsert` 无执行器 | 设计如此；CF-104 依赖 staging + OD-03 |

---

## 8. 剩余风险与必须的后续项

### 8.1 发布条件（GO with conditions）

- **C1（演示前必须，已关闭 2026-12-14）：** 在 RC2 SHA 上重跑 [`local-staging-rehearsal.md`](local-staging-rehearsal.md) 的六项实践，至少覆盖五容器启动、迁移门禁、`/health/ready`、试点手册、合成 webhook 与 scheduler 保留任务。已由 CF-188 在 RC2 SHA 重跑通过。
- **C2（合并策略，owner 决策，已关闭 2026-12-14）：** 将 `Dependencies — Python` 与 `Dependencies — Web` 提升为必需检查，或明确接受其为建议性检查。两项依赖审计已晋升为必需检查（`DECISION-20261214-01`）。
- **C3（真实外发前必须）：** 真实 staging 主机、DNS/TLS、真实 WorkOS 会话与 OD-03 发件域/DPA；在此之前 CF-104 不得启动。
- **C4（外部决策）：** CF-115/CF-116 的 CRM webhook/字段决策仍阻塞；不影响本机演示。
- **C5（建议）：** 接入容器/OS 镜像扫描；补在线模型红队；多副本部署前替换进程内限流。
- **C6（运营）：** 真实主机上的备份/恢复演练与队列备份（OD-07 目标为 Alibaba Cloud Frankfurt）仍需在购买资源后执行。

### 8.2 不应对外宣称的能力

在 C3 完成前，作品集与演示材料不应宣称：

- 已向真实收件人发送邮件；
- 已与真实 CRM（HighLevel）完成写入同步；
- 已在真实 staging/生产环境完成备份恢复或故障切换；
- 已以在线模型红队作为默认门禁，或容器镜像扫描已作为必需检查阻断合并（两者现状：在线红队运行器需显式配置模型凭据才会运行、未在 CI 默认执行；Trivy 镜像扫描为 informational、非必需）。

可以如实宣称：

- 九项必需 CI 在最新 RC2 上通过（另有 Trivy 镜像扫描 informational job）；
- 已提供在线模型红队运行器与合成对抗用例，但需显式配置模型凭据运行；
- 五容器本机组合拓扑、迁移门禁、备份恢复与故障注入均有可复现演练；
- 发送门、CSRF、邮箱验证、webhook 验签、DSR 与 suppression 哈希均有代码与测试证据。

---

## 9. 面向作品集与试点演示的验收口径

建议演示按以下顺序进行，全部在本机 Docker Compose 完成：

1. **启动与迁移：** 用 `infra/compose/docker-compose.staging.yml` + local rehearsal override 启动五容器；展示迁移一次性门禁与 `/health/ready`。
2. **入驻与权限：** mock 登录，完成试点 onboarding；展示 Owner/Admin/Member 的权限差异与 CSRF 失败路径。
3. **入站与工作流：** 发送一条合成 provider webhook，展示 inbox lead、workflow run 与 step 执行；重复投递展示 200 幂等，改内容展示 409。
4. **发送门与退订：** 展示发送门拒绝（suppression/暂停）与退订 token 单次消费；强调当前没有真实外发适配器。
5. **可观测性：** 展示 `GET /ops/status` 的积压计数、请求 ID 与 JSON 访问日志。
6. **DSR 与保留：** 创建导出、执行删除，展示 suppression 重写为加盐哈希与退订 token 清理。
7. **恢复演练：** 按 runbook 执行一次本机备份/恢复，展示迁移版本、行数与健康检查一致。

验收判据：上述七步全部可重复执行；九项 CI 在演示 SHA 上通过；演示材料明确区分“本机演练”与“真实部署”。

---

## 10. 附录：本次证据命令

```text
git log origin/main --oneline -8
uv run alembic heads
uv run pytest --collect-only -q
uv run pytest -m "not integration" --collect-only -q
uv run pytest -m integration --collect-only -q
DATABASE_URL=postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test2 \
  uv run pytest backend/communication/tests/test_send_entry_guard.py \
  tests/test_csrf_enforcement.py tests/test_security_headers.py \
  tests/test_auth_rate_limit_audit.py tests/test_dsr_unit.py \
  backend/identity/tests/test_auth_service.py -q
DATABASE_URL=postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test2 \
  uv run pytest tests/test_dsr_integration.py tests/test_retention_purge_integration.py -q
gh pr checks 471
gh api repos/gg320324492-lgtm/clientflow/rulesets/28853352
```

结果：迁移 head `0041_suppression_erased`；全量收集 1799；非集成 1084 通过；定向 48 + 4 + 22 通过；PR #471 九项检查通过；ruleset 必需检查七项（2026-12-13 时点；2026-12-14 起为九项）。
