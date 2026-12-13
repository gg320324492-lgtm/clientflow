# apps/web — ClientFlow 运营工作台

- **状态：** M7 应用骨架（CF-070）
- **栈：** Next.js 16 App Router · React 19 · TypeScript 严格模式 · pnpm
- **相关：** [ADR-101](../../docs/adr/ADR-101-frontend-backend-boundary.md) · [M7 范围决策](../../docs/decisions/DECISION-20261207-01-m7-scope.md) · [目录结构](../../docs/engineering/repository-structure.md)

## 边界

- 本应用是 FastAPI API 的纯客户端，**不导入任何后端 Python**。
- 租户身份只由服务端从会话派生；前端不读取、不传递 `tenant_id`。
- 浏览器只与 Next.js 同源通信，`next.config.ts` 将 `/auth/*`、`/api/*`、`/health/*`
  反向代理到 `CLIENTFLOW_API_ORIGIN`（默认 `http://127.0.0.1:8000`）。因此
  `HttpOnly` 会话 cookie 属于前端源，不需要 CORS 配置。

## 本地运行

前提：仓库根目录已按 [Local Development Guide](../../docs/engineering/local-development.md)
启动 API 与 PostgreSQL。

```powershell
# 1) 安装工作区依赖（在仓库根目录执行）
pnpm install

# 2) 让后端把登录成功后的浏览器送回前端
$env:AUTH_SUCCESS_REDIRECT_URL = "http://localhost:3000/"
$env:WORKOS_REDIRECT_URI = "http://localhost:3000/auth/callback"
uv run uvicorn apps.api.main:app --reload

# 3) 启动前端（新终端）
pnpm dev
```

打开 <http://localhost:3000>。未登录会跳转到 `/login`，页面上会显著标注
「开发模式登录（mock）」。登录流程整页跳转 `/auth/login`，由后端 mock provider
完成，随后回到工作区。

> 生产/预发布环境后端会拒绝以 `AUTH_PROVIDER=mock` 启动；前端不会放宽这一限制。
> OD-17 确定真实身份提供方后，只需更换后端认证配置，登录页面与会话处理不变。

## 目录

```text
apps/web
├── src/app
│   ├── layout.tsx                 # 根布局与全局样式
│   ├── login/page.tsx             # 登录页（客户端内容由 Suspense 包裹）
│   └── (workspace)                # 受保护路由组
│       ├── layout.tsx             # SessionProvider + AuthGuard + AppShell
│       ├── page.tsx               # 总览（CF-071 后续实现）
│       ├── leads/                 # 收件箱（CF-072）与详情（CF-073）
│       ├── reviews/               # 复核队列（CF-074）
│       ├── activity/              # 活动与运行详情（CF-076）
│       ├── automations/           # 自动化状态与紧急出站暂停（CF-075）
│       └── settings/              # 集成与设置（CF-077）
├── src/components                 # 导航、会话、三态、错误提示
└── src/lib                        # 导航配置、错误文案、登录回跳
```

手写源码最深到 L5（`src/app/(workspace)/activity/runs/[runId]/page.tsx`）；该
App Router 动态路由段是框架约定，不包含业务逻辑。

## 通用状态

`src/components/async-state.tsx` 提供 `LoadingState` / `EmptyState` / `ErrorState`：

- `AuthGuard` 用加载态等待会话，用错误态呈现网络失败并支持重试；
- 骨架页用空态明确说明「后续任务卡实现」；
- `presentApiError` 让 401（登录已过期，引导重新登录）与 403（角色无权限，
  引导联系管理员）拥有不同文案与动作。

## API 客户端

`packages/api-client` 目前是**手写的最小客户端**，只覆盖 `/auth/me`、
`/auth/tenant`、`/auth/permissions`、`/auth/logout`。它负责：

- 同源请求与 `credentials: "include"`；
- 变更请求自动附加 `X-CSRF-Token`（值来自可读的 CSRF cookie；默认 `cf_csrf`，
  HTTPS 部署为 `__Host-cf_csrf`，通过 `NEXT_PUBLIC_CSRF_COOKIE_NAME` 对齐后端）；
- 把 `application/problem+json` 映射为带 `status` / `code` 的 `ApiError`。

后续业务页面需要实体类型时，改用由 OpenAPI schema 生成的客户端，并提交生成物；
CI 漂移检查的接入方式在高频实体稳定后补充（生成命令与检查步骤会与生成一并提交）。
在此之前，手写客户端避免为尚未使用的端点引入生成器与漂移检查的维护成本。

## 两种暂停不可合并（CF-075）

`/automations` 把 ADR-015 落成两个彼此独立的控件，各有分区、措辞、端点与权限：

- **自动化暂停**（`workflow:manage`）：单条定义的 `status`，只阻断新触发；进行中的
  运行按已锁定版本继续。卡片上的「最近一次运行」只由运行自身状态决定，暂停不会
  改写它。
- **紧急出站暂停**（`settings:manage`，仅 Owner/Admin）：工作区级的发送闸门，阻断
  新的 provider 提交；不能撤回已提交给 provider 的请求。

两者不共享任何状态。`src/lib/automations.ts` 里的展示函数各自只读自己的来源，
测试对两个方向都有断言。

## 验证

```powershell
pnpm install
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```
