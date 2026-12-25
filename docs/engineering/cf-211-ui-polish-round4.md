# CF-211 界面细节第四轮：i18n 残留、CSRF 模板、布局一致性与观感项（全部 12 项）

Issue: [#523](https://github.com/gg320324492-lgtm/clientflow/issues/523)

本轮只改前端 `apps/web`、`infra/compose/.env.local-rehearsal.example` 与文档，不改后端、不改
信息架构。新增文案均同时写入 `apps/web/src/lib/i18n/messages/zh-CN` 与 `en-US`，无硬编码中文。
演示栈（`clientflow-rehearsal`）保持原样，另在本机以构建产物 + 反向代理到 `localhost:3000`
的方式用 Playwright（Edge）做了逐项复查。

## P1 · 功能性问题（4 项）

| # | 项目 | 做法 | 文件 | 测试断言 |
|---|---|---|---|---|
| 1a | 线索收件箱表头英文残留 | 去掉模块顶层 `const COLUMNS = [tr(...)]`，改为组件内按当前 `t` 生成 5 列表头，语言切换即时更新 | `app/(workspace)/leads/lead-inbox-list.tsx` | `leads-inbox.test.tsx`：English 下表头为 Contact / Source / Qualification state / Lifecycle state / Created at |
| 1b | 自动化状态页说明英文残留 | 六个模块常量（`AUTOMATION_PAUSE_EXPLAINER`、`AUTOMATION_PAUSED_NOTICE`、`AUTOMATION_ACTIVE_NOTICE`、`EMERGENCY_PAUSE_EXPLAINER`、`EMERGENCY_PAUSED_NOTICE`、`EMERGENCY_ACTIVE_NOTICE`、`EMERGENCY_READONLY_NOTICE`）改为导出 i18n key（`*_KEY`），组件用 `t(KEY)`，纯函数 `describeEmergencyPause` 在调用时 `tr(KEY)` | `lib/automations.ts`、`automation-list-section.tsx`、`automation-card.tsx`、`emergency-pause-section.tsx` | `automations.test.ts`（切换 en-US 后说明/标题/状态标签均为英文）、`automations-status.test.tsx`（English 下三段说明为英文且无中文残留） |
| 1c | 工作区营业时间星期英文残留 | `BUSINESS_DAYS`（含顶层 `tr`）改为 `BUSINESS_DAY_KEYS`（key + labelKey），组件内用 `t` 生成 `businessDays` 后再渲染 | `settings/workspace/workspace-settings.tsx` | `workspace-settings.test.tsx`：English 下星期为 Monday…Sunday，无中文星期 |
| 1d | 静态回归测试 | 新增 AST 回归测试：扫描 `apps/web/src` 非测试源码，若 `tr(...)` 调用不在函数/方法/getter 等延迟作用域内即失败（`tr` 读取模块级可变 `activeLocale`，导入时求值会冻结语言） | `lib/i18n/__tests__/no-module-level-tr.test.ts` | 全仓扫描通过（修复前仅命中上述 3 处，共 7 个调用） |
| 2 | 活动记录复制按钮无法分辨 | 卡片改为「覆盖式详情链接 + 内容在链接之外」：`.activity-run-cover` 仍覆盖整卡可点击，文案与复制按钮不再嵌在 `<a>` 内；每个复制按钮紧挨各自 ID 值（`.activity-run-meta-value` 内，工作流 / 线索 / 运行 ID 各一个），`aria-label` 保留「复制 工作流」等上下文语义并新增 `aria-label`「查看运行详情：{id}」 | `activity-run-list.tsx`、`globals.css`、`messages/*/activity.ts`（新增 `.11`） | `activity-feed.test.tsx`：卡片内三列各自找到对应的 copy 按钮且在 `.activity-run-meta-value`；`layout-css.test.ts` 校验 `.activity-run-copy-button` / `.activity-run-meta-value` |
| 3a | 本地演练模板缺 CSRF 变量 | `.env.local-rehearsal.example` 在 `SESSION_COOKIE_SECURE=false` 旁补 `NEXT_PUBLIC_CSRF_COOKIE_NAME=cf_csrf` 并写明原因：不安全 Cookie 下 API 发 `cf_csrf`，web 构建默认 `__Host-cf_csrf`，不匹配会让本地写操作 403 `csrf_failed` | `infra/compose/.env.local-rehearsal.example`、`docs/reviews/local-staging-rehearsal.md`（CF-211 注记） | 文档同步；`docs/runbooks/self-hosted-smoke-deployment.md` 与 `deployment-artifacts.md` 已有同名变量说明 |
| 3b | 编辑器 403 将 `csrf_failed` 误报为权限不足 | `describeIntegrationError` 在通用 403 之前判断 `error.status === 403 && error.code === "csrf_failed"`，返回「会话校验失败 / 请刷新页面后重试」并走 `retry` 下一步（不再提示找管理员）；新增中英文字典条目 `errors.integration.csrf.title/message` | `components/integration-error-notice.tsx`、`messages/*/errors.ts` | `workflow-editor.test.tsx`：保存遇到 403 `csrf_failed` 断言出现「会话校验失败」「请刷新页面后重试」，且不含「没有操作权限」「无权」 |
| 4 | 缺站点图标（`/favicon.ico` 404） | 新增 App Router `app/icon.svg`：圆角方块 + 路径绘制的 CF 字样，亮色 `#2456d6` 白字、暗色 `#7fa8ff` 深色字；Next 自动生成 `<link rel="icon" href="/icon.svg?...">`，无需改其它 meta | `apps/web/src/app/icon.svg` | `pnpm build` 路由表出现 `/icon.svg`；Playwright 在页头读到 icon link 且 `/icon.svg` 返回 200 |

## P2 · 布局细节（5 项）

| # | 项目 | 做法 | 文件 | 测试断言 |
|---|---|---|---|---|
| 5 | 活动筛选栏 4+1 | 「开始时间不早于 / 不晚于」收成 `.filter-field-daterange` 区间对（`role="group"`，标签「开始时间 / Start time」，两输入并排在 `.filter-daterange-inputs`）；`.filter-grid-activity` 固定 5 列一行（1080px 2 列、640px 单列）；`name`、查询参数与提示文案不变 | `activity-filters.tsx`、`globals.css`、`messages/*/activity.ts`（新增 `.12`） | `activity-feed.test.tsx`：按 group「开始时间」找到两个输入、同一容器、`started_after/started_before` 提交不变；Playwright 实测 5 列一行 |
| 6 | 线索详情状态卡 3+1 | 状态网格加 `detail-grid-status`：宽屏 `repeat(4, minmax(0, 1fr))` 一行四列，≤1080px 2×2，≤640px 单列；四列内 `.detail-row` 上下叠放，避免标签挤占值列；卡片顺序与内容不变（概览仍占满整行） | `lead-detail-view.tsx`、`globals.css` | `lead-detail.test.tsx`：4 张状态卡的标题按顺序位于 `.detail-grid-status`；`layout-css.test.ts` 校验 4 列；Playwright 实测 1920 四列 / 1000 两列 / 600 单列 |
| 7 | 「已到末页」位置统一 | 选择与线索页一致的**居中**：`.activity-pager` 由 `space-between` 改 `center`，`.review-pager` 也由 `space-between` 改 `center`（`.leads-pager` 原为居中），三类列表页脚统一居中 | `globals.css` | `layout-css.test.ts`：leads / review / activity 三个页脚均 `justify-content: center`；Playwright 活动页 `justifyContent=center` |
| 8 | 运行概览长 UUID 断行 | 5 个长 ID 字段（工作流 / 工作流版本 / 关联线索 / 关联 ID / 请求 ID）加 `run-definition-wide`，`grid-column: span 2`；≤420px 回落 `1 / -1` 防止单列网格被撑出隐式列 | `run-detail-sections.tsx`、`globals.css` | `run-detail.test.tsx`：概览内 5 个 `.run-definition-wide` 容器；`layout-css.test.ts` 校验 `span 2`；Playwright 1920 实测 6 列、5 个 ID 均单行无溢出（宽 414px） |
| 9 | 自动化页「刷新」按钮化 | 新增共享 `RefreshButton`（`button-ghost refresh-button` + 刷新图标 + `aria-label="刷新"`；`pending` 时 `data-pending="true"`、禁用按钮，CSS 让图标旋转）；预置自动化与紧急出站暂停两处接入，`pending` 取各自 `state.status === "loading"`；新增 `common.refresh` 词条 | `components/refresh-button.tsx`、`automation-list-section.tsx`、`emergency-pause-section.tsx`、`globals.css`、`messages/*/common.ts` | `automations-status.test.tsx`：两个按钮均为 `button-ghost refresh-button` 且含 svg，列表加载中 `data-pending=true` 且禁用，完成后恢复可点 |

## P3 · 观感小项（3 项）

| # | 项目 | 做法 | 文件 | 测试断言 |
|---|---|---|---|---|
| 10 | 暗色输入框边框对比偏弱 | 新增语义令牌 `--input-border`：亮色 `#b6c1cf`、暗色 `#586d8c`（对 `--surface` 3.21:1，达到 WCAG 1.4.11 非文本 3:1，相比原 `--border` 的 1.63:1 提亮一档且仍低于正文对比）；所有 `input/select/textarea` 规则（筛选栏、批量分配、线索备注、复核表单、集成凭据、编辑器字段、团队邀请）及营业时间 `input[type=time]` 改引用该令牌 | `globals.css` | `tokens.test.ts`：亮暗均有 `--input-border`，暗色对 surface ≥ 3.0 且高于 `--border`、低于 `--text`；Playwright 暗色实测 `borderTopColor = rgb(88, 109, 140)` |
| 11 | 总览「需要关注」空态 | 选择柔和的**对勾正常态**：无关注项时渲染 `role="status"` 的 `.overview-attention-empty`（成功色描边/浅底 + 圆形对勾图标），文案改为积极的「一切正常，当前没有需要处理的事项。 / All clear — nothing needs attention right now.」；区块标题保留 | `overview-dashboard.tsx`、`globals.css`、`messages/*/overview.ts`（更新 `.28`） | `overview-dashboard.test.tsx`：新增空态用例断言 `role=status` 文案、对勾图标、无关注链接、标题仍在 |
| 12 | 工作流编辑器工具栏文案 | 版本 / 活动版本 / 脏状态拆成三个带间距的 pill（`.editor-toolbar-pill`）：`草稿 v2`、`活动版本 v1`、`未保存修改`（警告色）/ `已保存`（成功色）；新增 i18n key `.24`–`.27`（en-US：Draft v{n} / Active version v{n} / Unsaved changes / Saved）；无草稿时仍显示「尚未载入草稿」 | `version-toolbar.tsx`、`globals.css`、`messages/*/editor.ts` | `workflow-editor.test.tsx`：pill 文本、类名与 `data-dirty`；English 下断言 Draft v2 / Active version v1 / Saved 且无中文；顺手修正两处原先因「没有未保存的修改」包含「有未保存的修改」而误通过的脏状态断言 |

## 验证

前台串行执行（worktree 内）：

```powershell
cd apps/web
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

结果：

- `pnpm lint`：0 error（2 条既有 `react-hooks/exhaustive-deps` warning，位于本轮未改动的文件）。
- `pnpm typecheck`：通过。
- `pnpm test`：**52 个测试文件 / 523 个测试全部通过**（新增 `no-module-level-tr.test.ts`，并补充/更新 leads、workspace settings、automations、activity、run-detail、lead-detail、overview、editor、layout-css、tokens 等断言）。
- `pnpm build`：通过，路由表新增 `/icon.svg`。

本机 Playwright（Edge，对 worktree 构建的 `next start` + 反代到 `localhost:3000` 演示 API）复查：

- 英文界面：线索表头 5 列为英文；自动化说明 / 刷新按钮为英文；工作区星期为 Monday…Sunday；活动卡片 aria-label 为 Copy Workflow / Copy Lead / Copy Run ID。
- 活动页：筛选栏单行 5 列（`grid-template-columns: 5 × 274.8px`），开始时间成对；复制按钮紧挨各自 ID；页脚居中。
- 线索详情：1920 下四张状态卡一行四列（268px×4），1000 下 2 列，600 下单列。
- 运行概览：6 列网格，5 个长 ID 字段占 2 列（414px），`getClientRects().length = 1` 无断行、无溢出。
- 编辑器工具栏：三个 pill 文本「草稿 v2 / 活动版本 v1 / 已保存」，`gap: 8px 10px`。
- 暗色：`--input-border = #586d8c`，输入框计算边框 `rgb(88, 109, 140)`；刷新按钮含 svg 图标。
- 图标：页面 `<link rel="icon" href="/icon.svg?...">`，`/icon.svg` 返回 200。

## 未做项与说明

- 线索详情页容器宽度比列表页窄一档：按任务要求本轮不改，保持现状。
- `.env.local-rehearsal` 为 git 忽略的本地文件，未提交；模板已同步，本地已由主窗口修复并验证。
- 未触发任何真实写操作（未暂停自动化 / 未保存草稿），CSRF 修复通过模板与单元测试验证；编辑器 `csrf_failed` 文案通过组件测试与错误分支覆盖验证。