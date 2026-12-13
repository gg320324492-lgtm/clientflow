# CF-181 · 通信发送链路与入站 webhook 安全审查

- 日期：2026年12月13日
- 范围：`backend/communication/delivery/gate.py`（发送门）、`backend/communication/outbound/service.py`（出站暂停）、`backend/communication/unsubscribe.py` 与 `backend/communication/suppression_service.py`（退订/suppression）、`backend/communication/webhooks/`（验签与入站服务）、`apps/api/routers/communication_webhooks.py`、`apps/api/routers/communication.py`、`apps/api/routers/outbound_pause.py`、相关模型与迁移。
- 性质：只读审查。除本报告与 `docs/engineering/issue-index.*` 外未修改任何文件；未修改业务代码。
- 方法：逐行代码阅读 + 全仓调用点检索 + 与既有测试断言、`docs/engineering/cf-064-send-gate.md`、`cf-108-webhook-unsubscribe.md`、`cf-061-suppression-service.md` 的设计声明比对。未运行测试套件（结论不依赖动态行为）。
- 结论：**有条件通过**（pilot 单租户场景可用）。未发现可直接利用的高危漏洞；两项中等风险（未认证入口缺少资源限制、webhook 多租户路由模型）应在对外暴露/多租户化之前处理；其余为低危、运营加固与已知的 OD-29 遗留。

---

## 结论摘要

通信链路的**安全骨架是扎实的**：

- 入站 webhook 的 HMAC 校验使用恒定时间比较，时间戳被绑定进签名，时间窗口对称，重放靠数据库唯一约束持久去重；
- 租户永远来自服务端 provider 配置，绝不从请求体解析；
- 发送门本身 fail-closed，暂停状态在门内与调用方事务以 `SHARE` 表锁串行化；
- 退订 token 只存 SHA-256 摘要、单次消费、跨租户撞摘要时拒绝猜测，suppression 与 token 在同一事务提交；
- 通信包内没有日志调用，错误消息不含 payload、签名、密钥或租户。

风险集中在四类：

1. **未认证 provider webhook 入口没有请求体上限，也没有限流**（M1）：仓库已有 `webhook_max_payload_bytes` 与 webhook 限流器，但只被线索入站路由消费，通信 webhook 路由读的是无界的 `request.body()`。
2. **webhook 路由模型天然只能服务单租户/单 provider**（M2）：resolver 只按 provider 名解析一个配置，数据库又把 provider 白名单固化为三个值；共享部署下无法为不同租户分别接收，配错即跨租户污染 suppression。
3. **发送门是孤岛，没有任何生产调用点**（M3）：当前不存在发送路径，所以“绕过”暂不成立，但“唯一入口”没有任何工程约束，未来接入 adapter 时极易被重试/后台任务绕过。
4. **OD-29 衔接缺口**（M4）：suppression 与退订 token 表仍存规范化明文地址，没有加盐哈希列，也没有保留清理任务。（CF-114 / CF-185 已闭环；见下方逐项状态。）

---

## 发现列表（按严重度）

### 高

无。

### 中

#### M1 · 未认证 webhook 入口缺少请求体上限与限流

- 位置：[communication_webhooks.py:65-88](../../apps/api/routers/communication_webhooks.py)（路由；`raw_body = await request.body()` 在 :74）、[webhooks.py:115-130](../../apps/api/routers/webhooks.py)（线索入站先例 `_read_limited_body`）、[webhooks.py:169](../../apps/api/routers/webhooks.py)（`service.enforce_rate_limit`）、[settings.py:73/76-78](../../apps/api/settings.py)（`webhook_max_payload_bytes`、`webhook_rate_limit_*`，仅被线索入站使用）。
- 触发条件：`POST /api/v1/webhooks/email/{provider}` 是无会话的公开入口；Starlette 的 `request.body()` 会把整个请求体缓冲进内存，HMAC 也是在完整读取之后才计算。该路由既不检查 `Content-Length`，也不复用全局 `webhook_rate_limiter`（[main.py:147-153](../../apps/api/main.py) 构造了它，但只有线索入站消费）。
- 影响：公网直连时，若干超大请求即可耗尽进程内存或让 CPU 停在 HMAC 上（DoS）。即使签名校验最终失败，资源已经消耗。当前 pilot 若置于带 `client_max_body_size` 的反向代理后风险下降，但仓库内没有任何部署层限制配置可作保证。
- 修复建议：复用线索入站的 `_read_limited_body(request, settings.webhook_max_payload_bytes)`（超限返回 413 problem），并对该路由接入按 provider + 来源 IP 的固定窗口限流（429）。两处应共享同一实现，避免再次分叉。

#### M2 · webhook 路由模型无法承载多租户共享部署

- 位置：[signature.py:62-67](../../backend/communication/webhooks/signature.py)（`ProviderWebhookConfigResolver.resolve(provider)` 只接收 provider 名，返回单一 `tenant_id`）、[signature.py:44](../../backend/communication/webhooks/signature.py)（`PROVIDER_PATTERN` 仅 1–16 字符）、[communication_webhooks.py:65](../../apps/api/routers/communication_webhooks.py)（路径只有 `{provider}`，没有租户/账号维度）、[models.py:642-645](../../backend/communication/models.py)（数据库 `CHECK provider IN ('sparkpost','mailgun','fake')`）。
- 触发条件：一个进程/一个数据库服务多个租户时，每个 provider 名只能映射到一个 `tenant_id`。若想用 `provider` 名编码租户（例如 `acme_sparkpost`），既会被 16 字符的 pattern 限制，也会被数据库白名单拒绝。
- 影响：多租户场景下无法为不同租户分别接收同一 provider 的 webhook；更危险的是，生产 resolver 一旦映射错租户，攻击者（或真实 provider）投递的退订/投诉会写进**另一个租户**的 suppression，形成跨租户数据污染且难以察觉。payload 本身无法选择租户，这一正面属性无法弥补配置层的单点映射。
- 修复建议：引入 `provider_account`（或 `webhook_endpoint_account`）表，以服务端账号/密钥标识解析 `(tenant_id, provider, secret)`，路由路径至少携带账号维度；数据库 provider 白名单改为外键/查找表；为“解析出的租户必须与账号归属一致”增加集成测试。

#### M3 · 发送门是孤岛：无生产调用点，“唯一入口”无强制约束

- 位置：[gate.py:1-36](../../backend/communication/delivery/gate.py)（文档声明调用方契约）、[gate.py:366-373](../../backend/communication/delivery/gate.py)（锁实现）、[docs/engineering/cf-064-send-gate.md](../engineering/cf-064-send-gate.md)（明确“does not call the adapter … real sending stays blocked”）。
- 证据：全仓检索 `SendGate(` 仅命中测试（`backend/communication/tests/test_send_gate*.py`）；`backend/` 与 `apps/` 的生产代码没有任何构造或调用。也就是说，当前不存在发送路径，因而不存在“暂停状态下绕过”的实例；但“所有发送路径必须经 gate”只存在于文档契约中，没有任何类型、lint 或架构测试强制。
- 影响：未来接入邮件 adapter 时，重试服务、后台任务或直接调用 delivery service 的代码都可以合法地绕过门；一旦绕过，工作流停止、紧急暂停、suppression、证据与频率配额全部失效。这是典型的“安全控制存在但可被新代码静默旁路”。
- 修复建议：在发送适配器接入卡中定义**唯一发送入口**（例如 `OutboundDispatcher.submit`），adapter 只接受该入口构造的已签名/已授权令牌；增加架构测试（禁止 gate 之外 import/调用 adapter）；重试路径必须重新进入 gate（或在提交时携带门签发的短时凭证）。

#### M4 · OD-29 衔接缺口：沟通表仍存明文地址，且无保留清理

- 状态（2026年12月14日复评，基线 `c2a131b`）：**已关闭**。以下逐项标注「已由 CF-114 关闭 / 仍存在 → CF-185 修复」。
- 原位置：[models.py:412-423](../../backend/communication/models.py)（suppression 以 `recipient_identifier` 标识收件人；无哈希列）、[models.py:579-581](../../backend/communication/models.py)（退订 token 同样存明文 `recipient_identifier`）、[20261207_0021_communication_suppression.py](../../backend/shared/database/migrations/versions/20261207_0021_communication_suppression.py)（列定义）、[suppression_service.py:65-96](../../backend/communication/suppression_service.py)（写入规范化明文）、[unsubscribe.py:101-112](../../backend/communication/unsubscribe.py)（消费时写 suppression）。
- 原证据：`OD-29` 已决定 suppression 应采用加盐哈希（[DECISION-20261209-03](../decisions/DECISION-20261209-03-od05-retention.md) §136/§147 记录该待办为 OD-05c）；但当前 schema 没有任何 `*_hash`/`salt` 列，保留清理任务也未覆盖 `communication_suppression` / `communication_unsubscribe_token`。
- 原影响：DSR 删除或保留到期后，收件人地址仍可长期读取；token 表在消费/过期后也没有清理，PII 无限累积。

逐项复评：

1. **加盐哈希标识与 `erased_at`** — **已由 CF-114 关闭**。`communication_suppression` 增加 `erased_at`（`0040_dsr_request`），`backend/dsr/erasure.py` 提供 `hmac-sha256:` 加盐派生，`is_suppressed` 通过 `lookup_identifiers` 同时匹配明文与哈希，因此擦除后发送门仍能拦截。
2. **DSR 擦除路径** — **CF-114 已实现，但存在生产阻断，由 CF-185 修复**。`communication_suppression` 上的 append-only 触发器拒绝一切 UPDATE，而 CF-114 的集成测试没有安装该触发器，掩盖了「擦除 UPDATE 在真实 schema 上失败」的问题。CF-185 新增迁移 `0041_suppression_erased`：仅放行「明文 → `hmac-sha256:...`、`erased_at` 由 NULL 变为时间戳、其余列不变」这一种 UPDATE，其它 UPDATE 与 DELETE 仍然拒绝；测试 schema 改用与迁移等价的触发器定义。
3. **正常删除路径（purge）** — **仍存在 → CF-185 修复**。`apps/worker/purge.py` 在物理删除 contact 批次后、同一事务内，对该租户中已无任何 contact 引用的地址调用与 DSR 共用的 `rekey_suppressions`（`backend/communication/suppression_service.py`），写入哈希、替换 `evidence_ref` 为 `purge-erased:<run>:<row>` 并标记 `erased_at`。仍被其它 contact 引用的地址保留明文，因为主体仍在。两条路径结果一致且幂等。
4. **retention 调度** — **仍存在 → CF-185 修复**。suppression 行本身按 OD-05「抑制必须比主体活得更久」永久保留（主体存在时保留明文，主体被物理删除/擦除后仅剩哈希，此为 Art. 17(3)(b) 拒绝删除的最小记录）；`communication_unsubscribe_token` 在 `expires_at` 早于宽限期截止后由 purge 删除，DSR 删除请求也会删除主体名下的 token 行，避免链接失效后明文地址继续留存。
5. **缺盐行为** — 与 DSR 保持一致：当确有 suppression 行需要重键而 `DSR_SUPPRESSION_SALT` 未配置时，purge 批次失败并回滚，不静默留下明文。

- 证据（CF-185）：[suppression_service.py](../../backend/communication/suppression_service.py) 的 `rekey_suppressions`、[purge.py](../../apps/worker/purge.py) 的 contact 批次重键与过期 token 清理、[dsr/service.py](../../backend/dsr/service.py) 的 token 删除、[20261214_0041_suppression_erased_rewrite.py](../../backend/shared/database/migrations/versions/20261214_0041_suppression_erased_rewrite.py)；回归测试见 `tests/test_retention_purge_integration.py` 与 `tests/test_dsr_integration.py`（两条路径都断言「只剩哈希、发送侧仍命中、幂等」）。

### 低

#### L1 · provider webhook 密钥不支持双密钥轮换

- 位置：[signature.py:47-59](../../backend/communication/webhooks/signature.py)（`ProviderWebhookConfig.secret` 单值）、[signature.py:145-147](../../backend/communication/webhooks/signature.py)（只对当前 secret 验签）。
- 影响：轮换密钥必须零窗口同步切换，旧密钥立即失效；轮换期间到达的合法投递会被 401 丢弃（provider 侧通常有重试，但会造成延迟与告警）。`settings.py:84` 的 `webhook_secret_rotation_max_overlap_seconds` 只服务于线索入站端点，不适用于此路径。
- 建议：配置支持 `(key_id, secret)` 集合与可选 `X-ClientFlow-Key-Id` 头，或在轮换期接受新旧两个 secret。

#### L2 · 退订 token 出现在 URL 路径，且 GET 会被安全扫描器预取

- 位置：[communication_webhooks.py:137-150](../../apps/api/routers/communication_webhooks.py)（GET 消费 token）、[:152-165](../../apps/api/routers/communication_webhooks.py)（POST 同样消费）、[:43-47](../../apps/api/routers/communication_webhooks.py)（`no-store`/`no-referrer`/`noindex`）。
- 影响：token 会进入反向代理与 uvicorn 访问日志；能读日志的人可在 token 被消费前替收件人退订。另，邮件安全网关（如 Safe Links）会预取链接并触发 GET，导致 token 在用户点击前被消费——法律效果仍是“已退订”（符合 CF-108 的 GET 语义），但用户点击时看到的是 `already used`，可能引发困惑与客服成本。
- 建议：访问日志对 `/api/v1/unsubscribe/` 路径脱敏；token TTL 保持短（当前由调用方传 `expires_at`，见 L5）；若在意扫描器，可让 GET 渲染确认页、由 POST 完成消费（注意：这会削弱“点一下即退订”的合规便利，需要产品决策）。

#### L3 · provider 白名单与 resolver 规则不一致

- 位置：[signature.py:44/150-168](../../backend/communication/webhooks/signature.py)（接受任意 `PROVIDER_PATTERN` 名称）、[models.py:642-645](../../backend/communication/models.py)（数据库只允许 `sparkpost`/`mailgun`/`fake`）。
- 影响：运维为新的合规 provider（如 `sendgrid`）配置 resolver 后，投递会在 commit 阶段触发 `IntegrityError`，被归类为存储错误返回 500（[service.py:167-183](../../backend/communication/webhooks/service.py)），而不是明确的配置错误，排障困难。
- 建议：把白名单统一到一处（数据库查找表并让 resolver 读同一来源），或在启动/配置阶段校验 provider 名，提前失败。

#### L4 · 退订仅对 token 绑定渠道生效

- 位置：[unsubscribe.py:87-112](../../backend/communication/unsubscribe.py)（按 `stored.channel` 消费并写 suppression）、[webhooks/service.py:151-165](../../backend/communication/webhooks/service.py)（provider unsubscribe 固定 `CommunicationChannel.EMAIL`）。
- 影响：当前只有 email 渠道，故无实际缺口；模型已为多渠道预留（`CommunicationChannel` 枚举是扩展点）。未来加入短信/站内信时，“邮件退订是否抑制所有渠道”需要明确产品/合规决策，否则会出现邮件退订后仍收到其他渠道营销的情况。
- 建议：在渠道扩展卡中显式定义退订粒度（每渠道 vs 全渠道），并让 `append_suppression` 支持一次写多行。

#### L5 · 退订 token 的 TTL 由调用方决定，过期/已消费记录无清理

- 位置：[suppression_service.py:150-170](../../backend/communication/suppression_service.py)（`expires_at` 为必填参数，无上限校验）、[models.py:528-536](../../backend/communication/models.py)（仅 `consumed_at` 可变更）。
- 影响：调用方可以签发超长 TTL 的 token；已消费/过期行永久保留明文地址与哈希。属于保留策略与调用契约问题，不是可利用漏洞。
- 建议：为签发设置最大 TTL（例如 30/90 天）并在服务层校验；配套清理任务（与 M4 一并做）。

---

## 已验证安全项（正面证据）

- **恒定时间比较**：[tokens.py:43-45](../../backend/shared/security/tokens.py) 使用 `hmac.compare_digest`；webhook 验签在 [signature.py:145-147](../../backend/communication/webhooks/signature.py) 先规范化再比较，不存在普通 `==` 比较。
- **时间戳绑定与重放**：签名覆盖 `timestamp + "." + raw_body`（[signature.py:94-97](../../backend/communication/webhooks/signature.py)），攻击者无法重放旧 body 换新时间戳；容忍窗口 300 秒（[:43](../../backend/communication/webhooks/signature.py)）且为对称窗口（[webhooks.py:87-95](../../backend/shared/security/webhooks.py)）；持久去重依赖数据库唯一约束（`tenant_id, provider, provider_event_id` 与 `(tenant_id, provider, idempotency_fingerprint)`，[models.py:618-630](../../backend/communication/models.py)），跨进程有效。
- **幂等/冲突语义**：fingerprint 排除 event id（[events.py:144-160](../../backend/communication/webhooks/events.py)），重复内容返回 200、同 id 异内容返回 409、新事件 202（[service.py:121-180](../../backend/communication/webhooks/service.py)）；唯一约束竞争被 `_classify_race` 归一化。
- **租户不可由 payload 选择**：tenant 来自服务端 `ProviderWebhookConfig`（[signature.py:47-59](../../backend/communication/webhooks/signature.py)、[service.py:108/139-141](../../backend/communication/webhooks/service.py)）；未知/畸形/禁用 provider 统一 401（[signature.py:150-168](../../backend/communication/webhooks/signature.py)）。
- **错误响应不泄露内部信息**：所有错误消息为固定通用文本，不含 payload、签名、期望签名、收件人或租户（[errors.py](../../backend/communication/webhooks/errors.py) 全文）；非法 JSON 与未知事件类型统一 422（[events.py:127-134](../../backend/communication/webhooks/events.py)）。
- **PII 最小化**：webhook 事件不存原始 payload，只存 SHA-256 摘要与内容指纹（[models.py:601-609](../../backend/communication/models.py)）；对方地址只进 suppression 历史。
- **发送门 fail-closed**：默认 sender resolver 恒返回 `None`（[gate.py:127-131](../../backend/communication/delivery/gate.py)）；所有检查总是执行并聚合 blocker，没有短路放行（[gate.py:281-340](../../backend/communication/delivery/gate.py)）；锁序固定为追加式证据表 → suppression → 暂停状态表（[:105-112/366-373](../../backend/communication/delivery/gate.py)），工作流行经 `SELECT ... FOR UPDATE`（[:383-418](../../backend/communication/delivery/gate.py)），关闭了检查到提交之间的竞态。
- **暂停控制**：状态写入为原子 upsert 且每次写入追加不可变审计事件（[outbound/service.py:1-17/113](../../backend/communication/outbound/service.py)）；读取需要 `settings:manage` + CSRF（[outbound_pause.py:76-100](../../apps/api/routers/outbound_pause.py)）。
- **退订安全属性**：token 只存摘要（[models.py:528-536](../../backend/communication/models.py)）；条件 `UPDATE ... RETURNING` 保证单次消费；全域撞摘要时返回 `invalid` 而非猜测（[unsubscribe.py:74-83](../../backend/communication/unsubscribe.py)）；suppression 与 token 同事务提交（[:101-112](../../backend/communication/unsubscribe.py)）；响应与结果对象不含 token、地址或内部 id。
- **权限边界**：`communication:read` 从 Viewer 起、`communication:manage` 从 Admin 起、`settings:manage` 从 Admin 起（[permissions.py:60-110](../../backend/identity/authorization/permissions.py)）；通信证据 API 租户取自服务端 `TenantContext`，响应只返回脱敏地址（[communication.py:1-60](../../apps/api/routers/communication.py)）。
- **日志**：`backend/communication/` 内无任何 logger/logging 调用（全包检索为空），敏感字段没有主动落日志的路径（URL 路径中的退订 token 属于访问日志层，见 L2）。

---

## 五个范围的逐项结论

| # | 范围 | 结论 |
| --- | --- | --- |
| 1 | 发送门与暂停绕过 | 门本身 fail-closed、锁语义正确；**但当前没有任何生产发送路径**，门未被接线，唯一入口无强制（M3）。暂停状态在门内以表锁读取，理论上不存在“门判定后、提交前插入暂停”的窗口；提交后到 adapter 调用前的窗口属于 ADR-015 允许的在途发送。重试/后台任务一旦出现必须重新过门。 |
| 2 | 入站 webhook 验签 | 恒定时间比较、时间戳绑定、对称 300s 窗口、数据库持久去重、通用错误、租户服务端解析——实现正确（见正面证据）。缺口：无请求体上限与限流（M1）、密钥不可双轮换（L1）、provider 白名单不一致（L3）、原始 body 在任何认证之前被完整缓冲。 |
| 3 | 退订与 OD-29 | token 摘要存储、单次消费、同事务写 suppression、跨租户撞摘要拒绝——安全。缺口：只按渠道生效（L4）、URL/日志与扫描器预取（L2）、TTL 无上限（L5）、明文地址与 OD-29 哈希方案未衔接且无清理（M4）。 |
| 4 | 多租户与权限 | 权限矩阵与 CSRF 正确；webhook 的租户解析来自服务端配置，payload 无法选择租户。但路由/resolver/DB 白名单共同把 webhook 限制为“每 provider 单租户”（M2），共享部署前必须重构，否则配置错误会造成跨租户 suppression 污染。 |
| 5 | 审计与日志 | 错误消息与结果对象不含敏感字段；通信包内无日志调用。剩余面：退订 token 在 URL 路径（访问日志）、suppression/token 表内明文地址的静态暴露（M4）。 |

---

## 建议后续卡片

| 建议卡 | 内容 | 对应发现 |
| --- | --- | --- |
| CF-182 | 通信 webhook 入口请求体上限与限流（复用线索入站实现，返回 413/429） | M1 |
| CF-183 | 发送适配器唯一入口与“必经发送门”的架构测试（adapter 接入的前置条件） | M3 |
| CF-184 | 多租户 webhook 账号模型：`provider_account` 表、租户维度路由、密钥轮换与 provider 白名单统一 | M2、L1、L3 |
| CF-185 | OD-29 落地：suppression/token 加盐哈希列、双写双读迁移、删除接口与保留清理任务 | M4、L5 |
| CF-186 | 退订 token 的日志脱敏与 TTL 上限/清理 | L2、L5 |

> 说明：以上卡片仅为建议清单，本卡不创建 issue、不修改业务代码。

---

## 后续处置状态（CF-183，2026年12月13日）

CF-183 修复了本报告中的 M1 与低危 L1/L2/L3/L5；L4（退订仅按渠道）与 M2/M3/M4 仍按各自卡片推进。原「建议后续卡片」中的编号是审查时的提案，实际排期以 issue 索引为准。

| 发现 | 状态 | 落地内容 |
| --- | --- | --- |
| M1 · 未认证入口无请求体上限与限流 | **已修复** | `POST /api/v1/webhooks/email/{provider}` 在读取 body 前先校验 provider 白名单，再按 provider+客户端 IP 用 `backend/shared/security/rate_limit.py` 固定窗口限流（超限 429），随后用共享的 `backend/shared/http.py::read_limited_body` 流式限长（超限 413）。线索入站路由改用同一实现，避免再次分叉。阈值由 `COMMUNICATION_WEBHOOK_RATE_LIMIT_*` 配置。 |
| L1 · 密钥不可双轮换 | **已修复** | `ProviderWebhookConfig` 新增 `previous_secret`；验签对当前与上一把密钥都做恒定时间比较。轮换步骤见 [`docs/engineering/cf-183-webhook-hardening.md`](../engineering/cf-183-webhook-hardening.md)。 |
| L2 · 退订 token 进入访问日志 | **已修复** | 访问日志把 `/api/v1/unsubscribe/{token}` 的路径脱敏为 `/api/v1/unsubscribe/[redacted]`；查询串本来就不记录。GET 预取仍会消费 token 这一行为未改变（属产品取舍）。 |
| L3 · provider 白名单不一致 | **已修复** | 路由、签名解析与数据库 `CHECK` 统一由 `backend/communication/providers.py` 的 `SUPPORTED_PROVIDERS` 派生；未知 provider 在读取 body 前返回与业务层相同的通用 401。 |
| L5 · 退订 token TTL 无上限 | **已修复（签发上限）** | `issue_unsubscribe_token` 新增 `max_ttl`，默认 `DEFAULT_MAX_UNSUBSCRIBE_TOKEN_TTL`（30 天）；超限抛出 `ValueError` 而非静默截断。配置项 `UNSUBSCRIBE_TOKEN_MAX_TTL_SECONDS` 供调用方传入。过期 token 仍按既有语义返回 `invalid`。token 表的主动清理仍归 OD-29 工作（CF-185）。 |
| L4 · 退订仅按渠道 | 未处理 | 记录在案，建议随 M2/OD-29 结构调整。 |
| M3 · 发送门无生产入口 | **已修复（CF-184）** | 见下节「后续处置状态（CF-184）」。 |
| M2 · webhook 仅支持单租户 | **护栏已落地（CF-184）**；多租户账号模型未做 | 配置构造时校验每个 provider 只映射一个租户，冲突则启动失败；共享部署要求写入 runbook。完整的 `provider_account` 模型仍待独立卡片。 |
| M4 · OD-29 明文地址 | 未处理 | 归 CF-185。 |

---

## 后续处置状态（CF-184，2026年12月13日）

CF-184 把 M3 固化为代码护栏，并为 M2 增加启动期配置校验与运营文档；不实现真实发送 adapter，也不引入多租户 webhook 账号模型。

| 发现 | 状态 | 落地内容 |
| --- | --- | --- |
| M3 · 发送门是孤岛 | **已修复** | 新增唯一发送入口 [`backend/communication/delivery/send.py`](../../backend/communication/delivery/send.py)：`authorize_send` 是生产代码里唯一的 `SendGate()` 构造点，只对 `allowed` 且无 blocker 的决策签发不可伪造的 `SendPermit`（构造需要模块私有 token）；`dispatch_email` 是唯一 adapter 调用点，运行时校验 permit 类型、token、决策、operation key 与收件人后才发送。架构测试用 AST 扫描 `backend/` 与 `apps/`，断言 `SendGate(` 只出现在该入口；反例测试证明直接构造 permit、伪造对象、携带拒绝决策或复用其他 operation key 的发送都会被拒绝。 |
| M2 · webhook 路由只能服务单租户 | **护栏已落地，模型未改** | [`signature.py`](../../backend/communication/webhooks/signature.py) 新增 `validate_single_tenant_per_provider`，`StaticWebhookConfigResolver` 在构造时校验：同一 provider 映射到多个 tenant 立即抛出 `WebhookConfigError`，进程启动失败而不是按 dict 顺序路由。`docs/runbooks/pilot-onboarding.md` §4.6 记录每 provider 单租户限制与共享部署要求。完整的租户维度路由、`provider_account` 表、密钥轮换与 provider 白名单统一仍按索引中的多租户卡片推进。 |
