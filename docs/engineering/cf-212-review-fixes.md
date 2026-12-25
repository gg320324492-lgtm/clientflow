# CF-212 复查修复：线索概览布局回退、英文冒号标签间距与细节小项

Issue: [#525](https://github.com/gg320324492-lgtm/clientflow/issues/525)

对 CF-211 合并后的界面进行复查，修复 5 项问题。仅涉及 `apps/web` 与文档。

## 1. P1 回归：线索概览键值对变成上下堆叠

- **根因**：CF-211 在 `apps/web/src/app/globals.css` 追加的 `.detail-grid-status .detail-row`（以及 `@media (max-width: 1080px)` 内同名规则）是后代选择器。四张状态卡是 `.detail-grid-status` 的直接子 `section.detail-card`，而线索概览包在 `.detail-grid-status > .detail-span-full` 内，也被该规则误伤，导致 6 行键值对变成上下堆叠。
- **改法**：选择器收窄为 `.detail-grid-status > .detail-card .detail-row`（两处），概览恢复 `minmax(120px, 180px) minmax(0, 1fr)` 的左右并排；四张状态卡在 >1080 仍上下叠放、≤1080 为 2×2、≤640 为单列。
- **测试**：`apps/web/src/app/__tests__/layout-css.test.ts` 新增断言：叠放规则必须限定直接子 `.detail-card`，不存在未限定的 `.detail-grid-status .detail-row` 后代选择器，且基础 `.detail-row` 仍为左右两列。

## 2. P2 英文排版：冒号结尾标签与值拼接缺少空格

- **根因**：en-US 字典中部分内联标签以半角 `:` 结尾，JSX 中 `{t("…")}` 后直接紧跟 `{expr}` 或内联元素，没有空格分隔。
- **改法**：按「en-US 值以半角 `:` 结尾 + `t("…")}` 后无空白且紧跟 `{expr}` / 内联元素」全量重扫，共命中 28 个冒号标签 key、26 处拼接。采用给 en-US 字典中这些内联标签的冒号后补尾随空格的做法（zh-CN 使用全角冒号，不额外加空格，避免中文出现「： 值」的空隙）。涉及字典文件：`activity.ts`、`automations.ts`、`editor.ts`、`leads.ts`、`reviews.ts`、`settings.ts`、`auth.ts`；渲染侧对应线索徽标、活动时间线、运行/步骤详情、复核表单与队列、自动化暂停/编辑器、设置连接测试结果等。
- **测试**：新增 `apps/web/src/app/__tests__/i18n-colon-spacing.test.ts`，扫描 en-US 字典中仍以半角冒号结尾（无尾随空格）的 key，若 JSX 中 `{t("…")}` 后无空白且紧跟 `{expr}` / 内联元素却没有 `{" "}` 则失败，防止回归。

## 3. P3 活动记录复制按钮点击区偏小

- **改法**：`.activity-run-copy-button` 由 `min-height: 22px` 调整为 `min-width: 24px; min-height: 24px`，保持与 ID 值同行对齐。
- **测试**：`apps/web/src/app/__tests__/a11y-baseline.test.ts` 新增最小 24×24 断言。

## 4. P3 活动筛选区间子标签重复

- **改法**：zh-CN `activity.app-workspace-activity-activity-filters.7/8` 改为「不早于 / 不晚于」，en-US 改为 `Not earlier than / Not later than`；参数名与行为不变。
- **测试**：`apps/web/src/app/(workspace)/activity/__tests__/activity-feed.test.tsx` 同步标签断言。

## 5. P3 自动化最近一次运行块「已成功 已结束」读感重复

- **改法**：`apps/web/src/app/(workspace)/automations/automation-card.tsx` 中，已结束运行只保留结果徽标与时间信息，不再渲染 `progressText`（「已结束」/`Finished`）；进行中的运行仍展示进度说明。
- **测试**：`apps/web/src/app/(workspace)/automations/__tests__/automations-status.test.tsx` 改为断言已结束运行不再出现重复的「已结束」文字。
