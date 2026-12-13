# CF-169 · 审查（安全）— 认证、会话与租户选择复核

- 审查对象：`main`（截至 CF-170 合并后的快照）
- 审查方式：只读静态复核（代码 + 迁移 + 现有测试），未修改业务代码、未新增依赖
- 审查范围：`backend/identity/auth/`、`backend/identity/tenant/`、`backend/identity/authorization/`、`apps/api/routers/auth.py`、`apps/api/routers/tenant.py`、`apps/api/dependencies.py`、`apps/api/auth_cookies.py`、`apps/api/auth_wiring.py`、`apps/api/settings.py`、`apps/api/main.py`，以及 `packages/api-client/src/client.ts` 的调用侧配合

## 一、结论摘要

**结论：有条件通过，可进入受限内测（pilot），不建议直接进入公开生产。**

- 认证核心（OAuth state/PKCE、服务端会话、Cookie 属性、租户选择校验、角色权限矩阵）实现扎实，未发现可绕过的认证或跨租户越权缺陷。
- 存在 **1 个系统性高危缺口**：除两个端点和外，几乎所有状态变更端点只做权限校验，**没有服务端 CSRF 强制校验**；当前主要依赖 `SameSite=Lax` 兜底。设计上已有双提交 CSRF 机制且前端每个变更请求都会带 `X-CSRF-Token`，但服务端未消费它，形成“看起来有、实际大部分没生效”的纵深防御缺口。
- 存在 **1 个可导致账号接管的类别中危问题**：IdP 返回的邮箱未校验 `email_verified`，却被用于把登录身份绑定到“按邮箱预置”的用户，预置邀请可能被同邮箱的未验证身份接管。
- 其余为低危加固项（Cookie 前缀、安全响应头、无登录限流、对象级授权助手未被使用等）。

pilot 前建议至少修复 **F-01、F-02**；若 pilot 仅限内部可信用户且 `SESSION_COOKIE_SAMESITE=lax` 保持不变，F-01 可作为首批迭代项跟踪。

---

## 二、发现列表（按严重度排序）

### F-01 【高】状态变更端点缺少服务端 CSRF 强制校验（系统性）

**位置**
- `apps/api/dependencies.py:80-104`（`require_csrf` 已实现且实现正确，但仅被两处使用）
- `apps/api/routers/auth.py:185`（`POST /auth/logout` 使用了 `require_csrf`）
- `apps/api/routers/tenant.py:148`（`POST /auth/tenant` 使用了 `require_csrf`）
- `apps/api/main.py`（无全局 CSRF 中间件 / 路由级依赖）
- 其余写端点（仅权限依赖，无 CSRF）：`apps/api/routers/leads.py:580`（线索指派）、`team.py:227`（邀请成员）、`workspace.py:109`、`workflows.py:254` 起、`review_queue.py:216`、`communication.py:190`、`webhook_endpoints.py:236/357/381/410/432`、`email_connections.py:210-315`、`highlevel_connections.py:214-337`、`followup_stops.py:113`、`assistant.py:203`、`operations.py:209`、`run_control.py:290-474`、`outbound_pause.py:82/100` 等
- 调用侧：`packages/api-client/src/client.ts:931-935`（所有非安全方法自动附加 `X-CSRF-Token`，证明前端已按双提交约定发送）

**证据**
`require_csrf` 通过“请求头 == cookie 常量时间比较”且“`hash_token(header)` == 服务端会话 `csrf_hash`”完成校验，实现是正确且强于普通双提交的。但全仓仅 `auth.py`、`tenant.py` 两处引用：

```text
$ grep -rn "Depends(require_csrf)" apps/api/routers
apps/api/routers/auth.py:185
apps/api/routers/tenant.py:148
```

而 `AuthorizationService` 依赖链（`dependencies.py:138-168`）只做角色权限判断，不涉及 CSRF。`main.py` 中也没有注册 CSRF 中间件。

**影响**
在 `SameSite=Lax` 被绕过或不生效的场景下（同站兄弟子域被攻陷、旧浏览器 / 内嵌 WebView、未来误改 SameSite 配置、非浏览器客户端），攻击者可在受害者已登录时诱导其浏览器对 `POST/PATCH/PUT/DELETE` 端点发起跨站请求，执行线索指派、邀请/改角色、发布工作流、创建/轮换 Webhook 端点与集成凭据、暂停外呼等敏感操作。当前没有 CORS 中间件、且 `SameSite=Lax` 会阻止跨站写请求携带会话 Cookie，因此**当下实际可利用性被显著削弱**，但这与项目明确实现的双提交 CSRF 机制不一致，属于高危纵深防御缺口。

**建议修复**
1. 在应用层加**全局**强制：对 `POST/PUT/PATCH/DELETE` 统一依赖 `require_csrf`（例如自定义 `APIRoute` 类或 `app.router` 级依赖），仅对公开端点做显式豁免：`/auth/login`、`/auth/callback`、健康检查、入站 Webhook（走签名校验）、退订等。
2. 增加回归测试：遍历路由表，断言“所有非安全方法且非白名单的端点都依赖 CSRF 校验器”，防止新端点漏加。
3. 可考虑将 CSRF token 与 `Origin`/`Sec-Fetch-Site` 校验叠加。

**复现步骤（概念验证，需在关闭 SameSite 或同站子域条件下）**
1. 受害者登录，获得 `cf_session`/`cf_csrf` Cookie（`SameSite=Lax`）。
2. 攻击者页面自动提交 `POST /api/v1/leads/{id}/assignment`（携带受害者 Cookie 的跨站写请求）。
3. 观察：服务端仅校验权限，未校验 `X-CSRF-Token`，请求被正常处理。
   - 注：现代浏览器下 Lax 不会为该跨站写请求附带 Cookie，故当前默认配置下会因 401 失败；该步骤在 Lax 被放宽或同站子域攻击时成立。

---

### F-02 【中】IdP 邮箱未验证即用于账号绑定，预置邀请可被接管

**位置**
- `backend/identity/auth/provider.py:112-116`（`identity_from_payload` 直接取 `profile["email"]`，未检查 `email_verified` / `verified`）
- `backend/identity/auth/service.py:223-235`（`_get_or_create_user`：先按 subject 匹配；否则按小写邮箱匹配 `auth_subject IS NULL` 的预置用户并回填 subject）
- `apps/api/routers/team.py:177-201`（`_create_invitation` 按邮箱预置 `User`，`auth_subject` 为空）

**证据**
```python
# provider.py:112-116
email = profile.get("email")
if not isinstance(email, str) or not email:
    raise ProviderError(...)
# 未读取 profile.get("email_verified")

# service.py:225-229
user = await self._db.scalar(select(User).where(func.lower(User.email) == email))
if user is not None:
    if user.auth_subject is not None:
        raise IdentityConflictError(...)
    user.auth_subject = subject   # 直接绑定
```

**影响**
被邀请人的账号由管理员按邮箱预置（`auth_subject=NULL`）。若 IdP 在某种配置下返回未验证或可被用户自行设置的邮箱（或未来接入第二个 IdP / 组织域共享邮箱），攻击者可用该邮箱完成登录，被自动绑定到受害者预置的用户与成员关系，实现账号接管。风险高低取决于 WorkOS 是否强制验证邮箱，但代码层面没有防御。

**建议修复**
1. 解析身份时要求显式验证标记（如 `email_verified is True`），否则拒绝绑定。
2. 邀请改为携带一次性邀请令牌（`invitation_id + nonce`）完成绑定，而不是仅凭邮箱相等；
3. 或仅当存在与“邮箱 + 租户”对应的待接受邀请记录时才允许 email 自动绑定，并在绑定后消费邀请。

---

### F-03 【低】Cookie 未使用 `__Host-` 前缀，且缺少统一安全响应头

**位置**
- `apps/api/settings.py:41-48`（Cookie 名与 SameSite/Secure 配置）
- `apps/api/auth_cookies.py:18-37`（`Path=/`、`Secure`、`HttpOnly`、无 `Domain`）
- `apps/api/main.py`（未注册安全响应头中间件）

**证据**
会话 Cookie 已是 host-only（未设置 `Domain`）、`Path=/`、`Secure`、`HttpOnly`、`SameSite=Lax`，基础属性正确；但名称为 `cf_session`/`cf_csrf`，未使用浏览器强制的 `__Host-` 前缀。应用也未设置 `Content-Security-Policy`、`X-Frame-Options`/`frame-ancestors`、`X-Content-Type-Options: nosniff`、`Referrer-Policy`。

**影响**
`__Host-` 前缀可防子域写入同名 Cookie（Cookie tossing）；缺少 `frame-ancestors`/`X-Frame-Options` 使登录页可被点击劫持（虽写操作仍受 CSRF/权限约束）。均为加固项，不构成直接越权。

**建议修复**
会话与 CSRF Cookie 改用 `__Host-cf_session`/`__Host-cf_csrf`（需保持 `Secure`、`Path=/`、无 `Domain`），并统一增加安全响应头中间件。

---

### F-04 【低】登录/回调缺少速率限制与失败审计

**位置**
- `apps/api/routers/auth.py:82-104`（`/auth/login`）、`107-179`（`/auth/callback`）
- `backend/identity/auth/service.py:75-107`（登录成功才写会话，失败无审计记录）

**证据**
OAuth 起始与回调端点没有任何限流；`ProviderError` 直接映射为 `502 identity_provider_error`，未记录失败上下文；CSRF 失败、身份冲突、禁用账号等安全事件无结构化审计落地（仅异常路径返回问题响应）。

**影响**
可被用于放大对 IdP 的请求（资源消耗）或探测；安全事件缺失会削弱事后取证能力。低危。

**建议修复**
对 `/auth/login`、`/auth/callback` 加基于 IP/会话的固定窗口限流（可复用 `FixedWindowRateLimiter`），并对登录失败/冲突/CSRF 失败写审计事件。

---

### F-05 【低】对象级授权助手 `require_object`/`ensure_tenant_owned` 未被任何路由使用

**位置**
- `backend/identity/authorization/service.py:46-56`（`require_object` / `require_object_permission`）
- `backend/identity/authorization/policies.py:22-29`
- 实际路由均以 `authz.context.tenant_id` 传入服务层做过滤，例如 `apps/api/routers/leads.py:194/458/484/544/600/658/729`

**证据**
```text
$ grep -rn "require_object\|ensure_tenant_owned" apps backend --include=*.py | grep -v tests
（仅定义处，无调用）
```

**影响**
跨租户安全目前依赖“每个查询都正确带 `tenant_id` 谓词”的约定，而非统一的对象级校验入口。已抽样的 `leads` 路由传入的均为服务端派生租户，未发现越权；但缺少强制机制，新端点容易漏写。属设计债，低危。

**建议修复**
在仓储/服务层统一以 `TenantContext` 注入过滤条件，或在返回对象的出口处统一调用 `ensure_tenant_owned`，并删除或真正启用该助手。

---

### F-06 【低】Provider 声明未做长度约束

**位置**
- `backend/identity/auth/service.py:218-221`（`subject`/`email` 仅去空）
- `backend/identity/models.py:115/125/127`（`auth_subject`=255、`email`=320）
- `backend/identity/auth/provider.py:111-116`

**影响**
超长 `subject`/`email` 会在写库时触发 DB 约束错误并返回 500；可作为低成本的健壮性/轻微 DoS 面。低危。

**建议修复**
在解析/绑定前校验 `len(subject) <= 255`、`len(email) <= 320`，超限抛 `ProviderError`/`IdentityConflictError` 映射为 400。

---

### F-07 【低】已选租户失效时返回 403 且无回退提示

**位置**
- `backend/identity/tenant/service.py:76-94`（显式选择无效即 `TenantAccessDeniedError`，不回退到其它有效成员）
- `apps/api/dependencies.py:119-135`（映射为 `403 tenant_access_denied`）

**影响**
多租户用户若所选的租户被停用/成员被挂起，而仍有其它有效租户，会得到 403 而非“请重新选择”；需客户端显式再次 `POST /auth/tenant` 才能恢复。属可用性问题，非越权。

**建议修复**
当所选成员不可选中、但存在其它可选成员时，返回 `409 tenant_selection_required`（并在响应中提示重新选择），或自动清空会话选择并要求重选。

---

## 三、已验证为安全的检查点

1. **会话固定（Session Fixation）**：`/auth/callback` 每次成功登录都生成全新随机 32 字节 token（`auth/service.py:84,88-97`），请求方无法提供/复用会话标识，无固定风险。
2. **Cookie 属性**：会话 Cookie `HttpOnly=True`、`Secure` 默认 True 且 staging/production 强制为 True（`settings.py:47,112-113`）、`SameSite=Lax`、`Path=/`、未设 `Domain`（host-only）；CSRF Cookie 有意可被 SPA 读取（`auth_cookies.py:18-37`）。属性组合正确。
3. **双提交 CSRF 实现本身正确**：`dependencies.py:88-103` 同时比较 header 与 cookie，并将 header 的 SHA-256 与服务端会话 `csrf_hash` 比对，绑定到服务端会话，优于朴素双提交；仅在覆盖面上不足（见 F-01）。
4. **OAuth state 与 PKCE**：state 使用 HMAC-SHA256 签名，绑定 nonce、签发时间与 `redirect_uri`，并校验最大年龄与“未来时间容差”（`tokens.py:57-111`）；回调用常量时间比较 state cookie，PKCE 使用 S256（`tokens.py:114-118`）；授权码在服务端交换（`provider.py:63-96`），成功后清理临时 Cookie（`auth.py:178`）。
5. **会话存储与生命周期**：仅存 token/CSRF 的 SHA-256 摘要（`auth/models.py:52-53`、`auth/service.py:89-90`），token 具备 32 字节熵；绝对 + 空闲双重过期，空闲续期以绝对上限封顶（`service.py:126-138`）；撤销记录时间与原因而非删除（`models.py:34-43`、`service.py:164-179`）。
6. **禁用用户即时失效**：`resolve` 每次请求检查 `UserStatus.DISABLED` 并撤销会话（`service.py:130-135`）；登录路径同样拒绝禁用用户（`service.py:81-82,238-239`）。
7. **登出语义**：`POST /auth/logout` 需 CSRF，撤销服务端会话并清除两个 Cookie（`auth.py:182-193`）。
8. **租户选择无越权**：仅接受 `membership_id`，并只在“属于当前认证用户”的成员集合内匹配（`tenant/service.py:96-105`）；`tenant_id` 不参与决策，即使传入也被忽略（`tenant.py:72-79`）；`selectable` 要求成员 ACTIVE 且租户 ACTIVE（`tenant/context.py:26-32`）。
9. **跨租户不泄露存在性**：选择非本人成员与选择本人但失效成员返回同一 403（`tenant.py:152-158`）；对象级越权按 404 处理（`policies.py:22-29`、`errors.py:21-28`）。
10. **会话内选择的租户绑定可复验**：`selected_membership_id` 持久化在服务端会话，每次请求重新用 `list_memberships(user_id)` 校验归属与状态（`service.py` `resolve`），成员被挂起后立即失效。
11. **角色→权限矩阵最小化且无请求注入**：阶梯式矩阵（Viewer ⊂ Operator ⊂ Admin ⊂ Owner），角色只来自服务端 `TenantContext`（`permissions.py:61-119`、`authorization/service.py:18-48`）；每请求从 DB 读取角色，无陈旧权限缓存；`require_permission` 统一映射 403（`dependencies.py:145-168`）。
12. **受保护环境配置校验**：staging/production 下拒绝默认 `SESSION_SECRET`、拒绝不安全 Cookie、要求 `WORKOS_REDIRECT_URI` 为绝对 https，并拒绝 `AUTH_PROVIDER=mock`（`settings.py:85-121`；`auth_wiring.py:17-21`）。
13. **无 CORS 中间件**：默认同源策略下跨源脚本无法读写 API，叠加 `SameSite=Lax` 进一步压缩 CSRF 面（但这不能替代 F-01 的服务端校验）。

---

## 四、复现与验证说明

- 本次为静态审查；未运行集成测试（相关用例依赖 PostgreSQL，按卡要求单独进程执行）。
- 现有测试已覆盖的关键断言（可作为“安全行为”回归基线）：
  - `backend/identity/tests/test_auth_service.py`：仅存摘要、过期/撤销/禁用用户不解析、预置邮箱绑定 subject、同邮箱异 subject 冲突。
  - `backend/identity/tests/test_tenant_isolation_selection.py`：跨用户成员选择被拒、选择/回退规则。
  - `backend/identity/tests/test_authorization.py`：角色矩阵与对象级 404。
  - `backend/identity/tests/test_auth_provider.py`、`test_auth_tokens.py`：provider 解析与 state/PKCE。
- F-01 可用路由表遍历脚本验证：对 `app.routes` 中 `methods` 含非安全方法的端点，检查依赖链是否包含 `require_csrf`（预期当前仅 `/auth/logout`、`/auth/tenant` 命中）。

---

## 五、建议的后续工单

| 优先级 | 内容 | 关联发现 |
| --- | --- | --- |
| P0 | 全局 CSRF 强制 + 路由表回归测试 | F-01 |
| P0 | 邮箱验证标记校验 / 邀请令牌绑定 | F-02 |
| P1 | `__Host-` Cookie 前缀 + 安全响应头中间件 | F-03 |
| P1 | 登录/回调限流与安全事件审计 | F-04 |
| P2 | 统一对象级授权出口、Provider 声明长度校验、失效选择回退 | F-05/F-06/F-07 |
