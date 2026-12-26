# CF-219 · 正式结项修复：登录页布局稳定 + 全站清除「开发环境/环境说明」等非正式内容

- **Status:** Delivered（2026-12-26）
- **Issue:** [#539](https://github.com/gg320324492-lgtm/clientflow/issues/539)
- **PR:** [#540](https://github.com/gg320324492-lgtm/clientflow/pull/540)
- **关联文档：** [cf-216-design-refresh-phase3.md](cf-216-design-refresh-phase3.md)
- **后续审查：** [cf-220-closeout-audit.md](cf-220-closeout-audit.md)（2026-12-26 结项审查与清理）

## 1. 背景

owner 在正式结项复查时指出登录页两项问题，并要求按正式软件结项处理、不再体现仍在开发中或需要额外说明的状态：

1. 点击「环境说明」展开文字后，左侧黑色品牌区变宽；正常时黑边很小，内容来回变动不正确。
2. 界面上「开发环境」「说明」等非正式内容需全部删除。

本卡只做这两类修复；最终审查与清理另开卡片。

## 2. 登录页布局抖动根因与修复

**根因：** `apps/web/src/app/login/page.tsx` 用 `<main className="login-page">` 包裹登录页，而 `globals.css` 中 `.login-page` 为 `display: grid; place-items: center; padding: 32px 16px;`，使 `.login-shell` 按内容宽度居中收缩（四周出现小边距）；同时 `.login-shell` 使用 `minmax(0, 1fr) minmax(0, 1.06fr)` 两列比例。右列展开「环境说明」后内容变高/变宽，收缩后的网格容器宽度随之变化，左列品牌区按比例重算而变宽。

**修复（`apps/web/src/app/globals.css`）：**

| 选择器 | 修改 |
|---|---|
| `.login-page` | `display: grid; place-items: center; padding: 32px 16px;` → `display: block; padding: 0;`，登录页铺满视口，不再按内容收缩出边距。 |
| `.login-shell` | `grid-template-columns: minmax(0, 1fr) minmax(0, 1.06fr)` → `grid-template-columns: minmax(420px, 46%) minmax(0, 1fr)`，并加 `width: 100%`；删除 CF-216 区块里重复的 `.login-shell` 覆盖。左列宽度只由视口宽度决定（46%，最小 420px），与右列内容无关。 |
| `.login-panel` | 增加 `min-width: 0`，右列内容不会撑开网格轨道。 |
| `@media (max-width: 900px)` | `.login-shell` 回落 `minmax(0, 1fr)` 单列（原有断点语义不变）。 |

**验证：** Playwright（`channel=msedge`）对 `next build` + `next start` 产物实测，1280×900 下左侧品牌区宽度在「无 next / 有 next / 长 next / 注入可折叠内容折叠 / 展开 / 再折叠 / 移除」全部为 **581.89px**（1265px 可用宽度 × 46%，15px 为 `scrollbar-gutter: stable` 预留），390×844 单列下全部为 **375px**；右列展开 80 行文本 + 900px 宽内容块时品牌区宽度不变。

## 3. 删除的非正式内容清单

### 3.1 组件

| 文件 | 删除内容 |
|---|---|
| `apps/web/src/components/app-shell.tsx` | 侧栏品牌区 `<span className="env-badge">{t("common.envBadge")}</span>`（「开发环境」徽标）。 |
| `apps/web/src/components/login-panel.tsx` | 左侧品牌区 `env-badge`；表单卡内隐藏的 `.login-brand` 块（含 `env-badge`）；左侧底部 `login-brand-env`「本地开发与测试环境 · 真实凭据不经过本页面」；表单卡底部 `<details className="login-env-notes">`「环境说明」（含 `devBannerTitle` / `devBannerBody` / `footnote` / OD-17 说明）；顶部注释中的 OD-17 说明。保留版权行与主题/语言切换。 |
| `apps/web/src/lib/login-redirect.ts` | 注释中的「mock 登录流程」改为「登录流程」（非 UI 文案，一并清理）。 |

### 3.2 i18n 字典（zh-CN 与 en-US 同步）

| 键 | 处理 |
|---|---|
| `common.envBadge` | 删除（zh-CN「开发环境」/ en-US "Development"）。 |
| `auth.login.devBannerTitle` | 删除（「开发模式登录（mock）」/ "Development-mode sign-in (mock)"）。 |
| `auth.login.devBannerBody` | 删除（mock provider / staging / production 说明）。 |
| `auth.login.footnote` | 删除（OD-17 说明）。 |
| `auth.login.brandEnv` | 删除（「本地开发与测试环境 · 真实凭据不经过本页面」/ "Local development and test environment…"）。 |
| `auth.login.environmentTitle` | 删除（「环境说明」/ "Environment notes"）。 |
| `auth.login.submit` | 文案改为「登录工作台」/ "Sign in to workspace"（原「以开发身份进入工作台」/ "Enter the workspace with a development identity"）。 |

### 3.3 样式（`apps/web/src/app/globals.css`）

删除已无引用的规则：`.env-badge`（3 处）、`.dev-banner` / `.dev-banner strong` / `.dev-banner p`、`.login-card .dev-banner*`、`.login-env-notes*`（含 summary / body / heading）、`.login-brand-env`、`.login-footnote`（2 处）、`.login-card .login-brand`、`.login-brand .theme-toggle`，以及 `.app-brand, .login-brand` 合并选择器中的 `.login-brand`。

### 3.4 全量复查结果

对 `apps/web/src` 下全部非测试源码、样式与 zh-CN / en-US 字典扫描「开发环境」「开发模式」「环境说明」「本地开发」「开发身份」「mock」「OD-17」「演示」及英文对应词：除后端安全边界文档与测试代码外，前端 UI 文案与样式中已无残留。产品功能限制类文案（如「尚未实现」「暂未接入」）不在本卡范围，留待最终审查卡处理。

## 4. 测试

- 更新 `apps/web/src/components/__tests__/login-panel.test.tsx`：正式文案与「登录工作台」按钮；断言无 `.env-badge`、无 `.login-env-notes`、无 `<details>`、无 `.login-brand-env` / `.login-brand`，页面文本不含「开发环境/开发模式/环境说明/mock/OD-17/本地开发」。
- 更新 `apps/web/src/components/__tests__/app-shell.test.tsx`：断言外壳无 `.env-badge` 与「开发环境」。
- 更新 `apps/web/src/components/__tests__/language-switcher.test.tsx`：中英文按钮文案改为「登录工作台」/ "Sign in to workspace"，并断言中英文界面均无开发环境/环境说明/mock/OD-17 字样。
- 更新 `apps/web/src/app/__tests__/design-refresh-phase3.test.ts`：登录页不再包含环境说明/details/env-badge；校验已删除字典键不存在、`auth.login.submit` 新文案。
- 更新 `apps/web/src/app/__tests__/layout-css.test.ts`：新增「登录页布局稳定与正式化（CF-219）」4 项静态 CSS 断言（`.login-page` 铺满、`.login-shell` 固定分栏、900px 单列回落、已删除样式不存在）。
- 更新 `apps/web/src/lib/i18n/__tests__/messages.test.ts`：两套字典均不含非正式字样，已删除键不存在。
- 新增 `apps/web/src/app/__tests__/formal-closeout.test.ts`：扫描全部非测试源码/样式/字典，断言已删除标识符与非正式字样零残留。

**结果：**

| 命令 | 结果 |
|---|---|
| `cd apps/web && pnpm lint` | 通过（0 errors，2 个既有 react-hooks 警告） |
| `cd apps/web && pnpm typecheck` | 通过 |
| `cd apps/web && pnpm test` | 57 个测试文件 / 559 个测试全部通过 |
| `cd apps/web && pnpm build` | 通过（Next.js 16.5.0，14 个静态页面生成成功） |

## 5. Playwright 自查（msedge，生产构建）

- 场景：1280×900 与 390×844 × 亮/暗 × zh-CN/en-US，共 16 个场景（8 个登录页 + 8 个带 API mock 的工作台总览页）。
- 登录页：`.login-brand-panel` 宽度在基线 / 注入折叠内容折叠 / 展开 / 再折叠 / 移除五种状态完全一致（1280：581.89px；390：375px）；`/login`、`/login?next=/reviews`、长 `next` 路径三种入口宽度一致；`.login-panel` 的 x 与宽度在展开前后不变。
- 文案：所有场景页面文本均不含「开发环境」「开发模式」「环境说明」「本地开发」「开发身份」「mock」「OD-17」「演示」及英文对应词；DOM 中 `.env-badge` 数量为 0，登录页无 `<details>`。
- 布局：390 / 1280 均无水平溢出（`scrollWidth <= clientWidth`）；亮/暗主题与中英文切换正常。
- 控制台：所有场景 console error 0、pageerror 0。
- 截图与报告：`E:\labcairn-local\tmp\cf-219\shots\`、`E:\labcairn-local\tmp\cf-219\report.json`（临时目录，不入库）。
