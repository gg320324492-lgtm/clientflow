# apps/web — ClientFlow 运营工作台

- **状态：** 正式结项（CF-224 终检）— Next.js 16 运营工作台（M7 起，经 CF-198…219 多轮 UI 正式化与视觉升级）
- **栈：** Next.js 16 App Router · React 19 · TypeScript 严格模式 · pnpm
- **相关：** [ADR-101](../../docs/adr/ADR-101-frontend-backend-boundary.md) · [目录结构](../../docs/engineering/repository-structure.md) · [CF-222 结项终审与仓库清理](../../docs/engineering/cf-222-final-repo-audit.md) · [CF-224 全项目终检](../../docs/engineering/cf-224-final-check.md)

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

打开 <http://localhost:3000>。未登录会跳转到 `/login`；登录页为正式分屏设计，
点击「登录工作台」整页跳转 `/auth/login`，由后端身份提供方完成登录后回到工作区。
本地/测试/CI 使用 `AUTH_PROVIDER=mock`；生产/预发布环境后端拒绝以 `mock` 启动，
前端不会放宽这一限制。真实 WorkOS 登录仍需 OD-17 的 WorkOS 项目与凭据，届时只需
更换后端认证配置，登录页面与会话处理不变。

## 目录

```text
apps/web
├── src/app
│   ├── layout.tsx                 # 根布局与全局样式
│   ├── login/page.tsx             # 登录页（客户端内容由 Suspense 包裹）
│   └── (workspace)                # 受保护路由组
│       ├── layout.tsx             # SessionProvider + AuthGuard + AppShell
│       ├── page.tsx               # 总览
│       ├── leads/                 # 收件箱与线索详情
│       ├── reviews/               # 复核队列
│       ├── activity/              # 活动记录与运行详情
│       ├── automations/           # 自动化状态、紧急出站暂停与工作流编辑器
│       ├── settings/              # 集成与设置（含 team / follow-up / qualification / workspace）
│       └── loading.tsx / template.tsx  # 路由级加载与淡入
├── src/components                 # 外壳、导航、会话、三态、反馈原语与 ui/ 控件原语
└── src/lib                        # 导航、i18n、主题、错误文案、登录回跳与页面模型
```

App Router 的动态路由段（如 `activity/runs/[runId]`、`automations/[workflowId]/editor`）
是框架约定，不包含业务逻辑；业务逻辑位于 `src/lib/` 与 `packages/api-client/`。

## 通用状态

`src/components/async-state.tsx` 提供 `LoadingState` / `EmptyState` / `ErrorState`（以及 `Spinner` / `SkeletonLines`）：

- `AuthGuard` 用加载态等待会话，用错误态呈现网络失败并支持重试；
- `PendingButton` / `RefreshButton` / `ToastProvider` 提供统一的提交中、刷新与反馈形态；
- `presentApiError` 让 401（登录已过期，引导重新登录）与 403（角色无权限，
  引导联系管理员）拥有不同文案与动作。

## API 客户端

`packages/api-client` 是**手写的共享 TypeScript 客户端**（`src/client.ts` + `src/types.ts`），
覆盖认证、租户、线索、复核、活动、自动化、设置、团队、Webhook 端点等当前使用的端点。它负责：

- 同源请求与 `credentials: "include"`；
- 变更请求自动附加 `X-CSRF-Token`（值来自可读的 CSRF cookie；默认 `cf_csrf`，
  HTTPS 部署为 `__Host-cf_csrf`，通过 `NEXT_PUBLIC_CSRF_COOKIE_NAME` 对齐后端）；
- 把 `application/problem+json` 映射为带 `status` / `code` 的 `ApiError`。

ADR-101 规划了由 OpenAPI schema 生成客户端并提交生成物、接入 CI 漂移检查；当前实现
选择手写客户端（见 `docs/engineering/cf-070-app-shell.md`），尚未引入生成器与漂移检查。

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
