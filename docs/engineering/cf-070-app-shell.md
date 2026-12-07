# CF-070 — 应用骨架与导航

- **状态：** 已实现（M7 第一张前端卡）
- **日期：** 2026-12-07
- **Issue：** [#38](https://github.com/gg320324492-lgtm/clientflow/issues/38)
- **相关：** [ADR-101](../adr/ADR-101-frontend-backend-boundary.md) · [ADR-104](../adr/ADR-104-auth-session.md) · [ADR-105](../adr/ADR-105-tenant-context-authorization.md) · [M7 范围决策](../decisions/DECISION-20261207-01-m7-scope.md)

## 交付范围

本卡只交付容器，不交付业务页面：

- `apps/web`：Next.js 16 App Router + React 19 + TypeScript 严格模式；
- `packages/api-client`：认证与租户上下文的最小客户端；
- 登录/退出、路由保护、应用外壳与按权限过滤的导航；
- 可复用的 loading / empty / error 三态组件；
- 401 与 403 的差异化用户提示。

总览、线索收件箱、线索详情、复核队列、活动/运行详情目前只有明确标注的路由
骨架，数据展示由 CF-071…CF-076 分别实现。

## 认证边界

```text
浏览器 ──同源──▶ Next.js（rewrite）──▶ FastAPI /auth/*、/api/v1/*
   ▲                                      │
   └──── HttpOnly 会话 cookie（前端源）◀──┘
```

- 前端不导入后端 Python，也不接触会话 cookie 的值；
- CSRF 取值为可读的 `cf_csrf` cookie，变更请求自动放入 `X-CSRF-Token`；
- 租户与权限来自 `/auth/tenant`、`/auth/permissions`，前端从不提交 `tenant_id`；
- 登录页整页跳转 `/auth/login`，与生产走同一适配器边界。

`packages/api-client` 本卡采用手写最小传输层（任务卡允许「生成或手写」），只覆盖
骨架用到的认证端点。业务实体类型稳定后改用 OpenAPI 生成客户端并提交生成物，
届时在同一 PR 中接入生成命令与 CI 漂移检查；在此之前不为未使用的端点维护生成器。

本地运行时后端需要：

```text
AUTH_SUCCESS_REDIRECT_URL=http://localhost:3000/
WORKOS_REDIRECT_URI=http://localhost:3000/auth/callback
```

## 状态与权限

| 状态 | 触发 | 界面行为 |
|---|---|---|
| loading | 会话确认中 | 加载态，不渲染工作区内容 |
| unauthenticated | `/auth/me` 401 | 跳转 `/login?next=<原路径>` |
| forbidden | `/auth/tenant` 403 | 显示「没有访问权限」，不跳登录页 |
| error | 网络或其他失败 | 可重试错误态 |

导航项与 `dashboard:read`、`lead:read`、`review:read`、`workflow:read` 绑定；
没有权限的入口不会渲染。

## 为什么现在不做占位页

CF-075（自动化状态）与 CF-077（集成设置）被 M6 的 CF-113 / CF-063 阻塞。
`DECISION-20261207-01` 明确要求二者不进入导航且不建占位页。导航只展示现有
API 支撑的页面，避免向用户宣告不存在的功能。其余页面的路由骨架会明确写出
「由后续任务卡实现」，同样不展示任何伪造数据。

## 测试

- 导航项渲染、激活态、权限过滤，以及 CF-075/CF-077 入口不存在；
- 未登录跳转携带原目标；
- 401（登录已过期）与 403（无权限）文案和动作不同；
- 网络错误可重试；
- 登录页显著标注开发模式 mock；
- API 客户端 CSRF、problem-details、网络错误映射。
