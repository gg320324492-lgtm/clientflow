# CF-209 第三轮 UI 精修：一致性 + 布局密度 + 信息表达（全量 15 项）

Issue: [#519](https://github.com/gg320324492-lgtm/clientflow/issues/519)

本轮只改前端 `apps/web` 与文档，不改后端、不改信息架构，保持既有亮/暗主题与中英双语。
新增文案均同时写入 `apps/web/src/lib/i18n/messages/zh-CN` 与 `en-US`。

> **后续变更（CF-219）：** 第 9 项「开发环境徽标弱化」中的 `.env-badge` 已在 CF-219 正式结项时删除（见 [cf-219-formal-closeout.md](cf-219-formal-closeout.md)）。

## 一、必修 5 项

| # | 项目 | 做法 | 文件 | 测试断言 |
|---|---|---|---|---|
| 1 | 线索筛选整齐布局 | 「创建于之后 / 创建于之前」收进 `filter-field-daterange` 成对分组（`role="group"`，标签「创建时间 / Created」）；`.filter-grid` 固定 4 列两行，1080px 回落 2 列、640px 单列。筛选参数与行为不变 | `leads-filter-bar.tsx`、`globals.css`、`messages/*/leads.ts` | `leads-inbox.test.tsx`：按 group「创建时间」能找到两个日期输入 |
| 2 | 统一日期时间格式 | `formatDateTime` 默认选项按语言统一：zh-CN `2026年12月24日 16:25`、en-US `Dec 24, 2026, 16:25`；总览、活动、线索、设置、自动化全部改走该 helper，去掉秒 | `translate.ts`、`activity.ts`、`overview.ts`、`leads-inbox.ts`、`integration-format.ts` | `messages.test.ts`：中英默认格式不含秒；原有时间格式测试继续通过 |
| 3 | 文案一致性 | 「已到末页」统一；活动列表去掉重复的「共 N 条」，与线索页一样只保留「已加载 N 条」；自动化去掉「已结束：已成功」重复，改为「已结束」；「已锁定版本 v1」改为「v1（已锁定）」；「起始」改为「开始」 | `messages/*/activity.ts`、`automations.ts`、`automations.ts`、`activity-feed.tsx` | `activity-feed.test.tsx`、`automations-status.test.tsx` 更新断言；字典完整性测试通过 |
| 4 | 键值对标签列收窄 | `.detail-row` 改为 `minmax(120px, 180px) minmax(0, 1fr)`，640px 仍回落单列 | `globals.css` | `layout-css.test.ts`、现有详情页测试通过 |
| 5 | 按钮层级统一 | 团队页「发送邀请」提交按钮补 `button-primary`，与跟进策略/设置页表单提交一致；禁用态沿用 `.button-primary:disabled` | `team-section.tsx` | `team-section.test.tsx` 通过（原有行为断言不变） |

## 二、布局与密度 5 项

| # | 项目 | 做法 | 文件 | 测试断言 |
|---|---|---|---|---|
| 6 | 创建新版本表单布局 | 版本号 + 生效时间并排两列，描述独占一行，规则 JSON 文本域等宽字体并限定高度（180–360px 可调）；800px 以下回落单列 | `follow-up-policy-create.tsx`、`globals.css` | `follow-up-policy.test.tsx` 通过（字段 id/label 不变） |
| 7 | 设置标签栏 sticky | `.settings-tablist` 增加 `position: sticky; top: 0; z-index: 20; background: var(--bg)` 与底部边框；面板 `scroll-margin-top` 避免锚点被遮挡 | `globals.css` | `layout-css.test.ts` 通过 |
| 8 | 空态压缩 | `.state-empty` 纵向 padding 40px → 28px（约 -30%），图标 `opacity: .72`；`EmptyState` 组件 API 不变 | `globals.css` | 现有空态测试通过 |
| 9 | 开发环境徽标弱化 | `.env-badge` 改为透明底 + 警告色描边/文字，保持 AA 对比度；亮暗主题都使用语义令牌 | `globals.css` | `tokens.test.ts` 对比度校验通过 |
| 10 | 侧栏底部版本号 | 导航底部增加低调的「版本 0.1.0 / Version 0.1.0」（与 `package.json` 同步），窄屏隐藏 | `app-nav.tsx`、`globals.css`、`messages/*/common.ts` | `messages.test.ts` 字典完整性通过 |

## 三、信息表达 5 项

| # | 项目 | 做法 | 文件 | 测试断言 |
|---|---|---|---|---|
| 11 | 空状态按模块配图标 | 新增 `empty-state-icons.tsx`（插头 / 信封 / 链接 / 剪贴板 / 时钟 / 用户 / 脉冲 / 闪电 / 收件箱），统一线性风格且 `aria-hidden`；接入 CRM、邮件、Webhook、复核队列、跟进策略、团队、活动、自动化、线索 | `empty-state-icons.tsx` 及各模块组件 | 现有空态测试通过；图标均为 `aria-hidden` |
| 12 | 活动记录卡片 | 现有读模型仅返回 `workflow_id` / `lead_id`，不含名称，因此不改后端；为工作流/线索/运行三个 ID 提供复制按钮，保留完整值 `title` 提示；开始、结束、耗时合并到标题行一行时间摘要，元数据不再重复「结束」。**名称展示列为后续项** | `activity-run-list.tsx`、`globals.css` | `activity-feed.test.tsx`：短 ID、`title`、链接行为保持并通过 |
| 13 | 资格状态分布 | 六个小方块改为一条水平堆叠条 + 图例；图例仍按接口顺序展示全部 6 种状态与计数（含 0），零值淡化（`data-zero`），堆叠条只画非零段 | `overview-dashboard.tsx`、`globals.css` | `overview-dashboard.test.tsx`：6 个图例项、2 个非零段、4 个零值项 |
| 14 | 列表/表格统一视觉语言 | 线索列表表头改为表面色底 + 边框 + 圆角，行改为分隔线式悬停；团队/集成表格表头统一表面色底、容器圆角与边框；复选框尺寸与着色统一 | `globals.css` | 既有列表/表格测试与 `layout-css.test.ts` 通过 |
| 15 | 工作区语言可读标签 | 新增 `localeDisplayLabel`，`en`/`en-US` → 「英语 (en) / English (en)」，`zh-CN` → 「简体中文 (zh-CN) / Simplified Chinese (zh-CN)」，随界面语言本地化；未知代码原样展示 | `workspace-settings.tsx`、`messages/*/settingsAdmin.ts` | `workspace-settings.test.tsx`：断言「英语 (en)」 |

## 验证

前台执行：

```powershell
cd apps/web
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

## 后续项

- 活动记录显示工作流 / 线索名称：当前 `RunActivitySummary` 只含 ID，需后续在只读接口中补充名称字段后再展示。
