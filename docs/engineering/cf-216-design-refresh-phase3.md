# CF-216 视觉升级 3/3：登录页正式化 + 设置 / 自动化 / 工作流编辑器重设计

本阶段收尾方案 B · shadcn/ui zinc 中性黑白设计系统的剩余页面，并按 owner 要求把登录页改为企业级正式登录页。只改 `apps/web` 与文档，不改后端、不动业务逻辑与路由/查询参数，不引入新依赖。

> **后续变更（CF-219）：** 登录页的「开发环境」徽标、环境说明折叠块与「以开发身份进入工作台」按钮已按正式结项要求删除/改为「登录工作台」，布局也已稳定化；见 [cf-219-formal-closeout.md](cf-219-formal-closeout.md)。本文保留 CF-216 交付时记录。

---

## 1. P1 登录页正式化（`apps/web/src/components/login-panel.tsx`）

| 项 | 做法 |
|---|---|
| 左侧品牌区 | 深 zinc 渐变（`#1b1b1f → #111113 → #09090b`）+ `::before` 极克制网格纹理（radial mask 渐隐），替代原来的大块纯黑；顶部 CF 标 + ClientFlow + 环境徽标。 |
| 产品定位 | 正式表述「CRM 之上的 AI 线索运营层」/ "The AI lead operations layer above your CRM"，配 3 条稳健能力要点（线索入站与资格判定 / 人工复核与通信许可 / 全程可追踪、可恢复、可擦除），去掉口语化口号。 |
| 底部 | 环境说明「本地开发与测试环境 · 真实凭据不经过本页面」+ 版权/版本行。 |
| 右侧表单区 | 规范表单卡片（16px 圆角、1px 描边、轻阴影）：标题「登录 ClientFlow 工作台」、副标题「使用当前工作区的身份提供方继续。」、`next` 目标提示条、主按钮「以开发身份进入工作台」宽度拉满。 |
| 环境说明 | mock / OD-17 技术说明收敛到卡片底部可折叠 `<details class="login-env-notes">`「环境说明」，不再占据主视觉。 |
| 保留行为 | 整页跳转 `/auth/login`、`rememberLoginTarget`、`PendingButton` pending 态、右上角 `ThemeToggle` + `LanguageSwitcher` 全部保留。 |
| 主题与响应 | 亮/暗主题下左侧品牌面与右侧背景层次分明；900px / 480px 断点下品牌区收为顶部横条、隐藏要点与能力列表，390 / 1280 / 1920 无水平溢出。 |
| i18n | `zh-CN/auth.ts` 与 `en-US/auth.ts` 同步更新/新增 `auth.login.*` 文案，无硬编码中文。 |

## 2. 设置页（`apps/web/src/app/(workspace)/settings/`）

- 标签栏（`settings-tabs`）：改成 `sticky`（`top: 56px`，避开顶栏）下划线选中态；选中只改颜色与 `border-bottom`，字重与边框宽度恒定，保持 CF-206 的高度稳定、无水平抖动。
- 面板容器：`settings-tab-panel` 内各 `integration-section` 统一为 14px 圆角、1px 细边框卡片（20/22 内边距）；连接健康三态条、只读表格（资格规则/字段阈值/团队/跟进策略）统一 muted 表头、细分隔线与等宽数字。
- 卡片与表单：`detail-card` / `integration-card` / `integration-credential-form` / `team-invite-form` / `integration-confirm` 统一描边、圆角与控件层级；输入框/选择框统一 36px 高与 8px 圆角。
- 行为不变：loading / error / pending / confirm / 一次性凭据表单逻辑未改。

## 3. 自动化状态页（`apps/web/src/app/(workspace)/automations/`）

- 预置自动化卡片：统一卡片描边与 14px 圆角；最近一次运行块改为 `surface-muted` 小卡片并保留 CF-212 措辞（不重复「已结束」）；状态徽标沿用语义色。
- 紧急出站暂停：区块顶部 3px 危险色强调线；状态横幅改为左侧色条（暂停红 / 启用绿）；原因输入框与危险按钮按新控件规格统一；内联确认条使用 `danger-surface` 卡片。
- RefreshButton 与 i18n 保持不变。

## 4. 工作流编辑器（`apps/web/src/app/(workspace)/automations/[workflowId]/editor/`）

- 顶部工具栏：状态区收为 pill 分段（草稿 / 活动版本 / 已保存），按钮统一 34px 高与 8px 圆角；版本历史折叠区改为 hover 高亮的小标题行。
- 三栏：调色板 / 画布 / 检查器统一 14px 圆角卡片；画布改为 `surface-muted` 底 + 虚线边框 + 16px 点阵网格；节点卡片 hover 描边、选中态与 `focus-visible` 使用 zinc 焦点环；连线 chip 加 `→` 箭头且选中态反色。
- 配置检查器：字段 label、输入框、错误提示与版本确认弹窗按新主题统一；全部编辑/连线/删除/校验/发布/回滚/版本确认行为未改。

## 5. 测试

- 更新 `components/__tests__/login-panel.test.tsx`：正式文案、能力要点、环境说明折叠细节、`next` 目标路径。
- 更新 `components/__tests__/language-switcher.test.tsx`：登录页中英文标题与按钮文案断言。
- 新增 `app/__tests__/design-refresh-phase3.test.ts`：静态断言登录页品牌渐变/网格纹理、`details` 收纳、主题与语言切换保留、中英字典同步，以及设置标签栏 sticky 下划线、自动化与编辑器 CF-216 样式区块。
- 既有 lint / typecheck / test / build 全量通过。

## 6. 视觉升级三阶段总结

| 阶段 | 卡片 | 覆盖范围 |
|---|---|---|
| 1/3 | CF-213 | shadcn zinc 设计令牌、Inter 字体、控件原语、新应用外壳、总览、首版分屏登录页 |
| 2/3 | CF-215 | 线索收件箱 / 线索详情、复核队列、活动记录与运行详情、顶栏 Tooltip 溢出修复 |
| 3/3 | CF-216 | 登录页正式化（企业级）、设置 5 个标签、自动化状态页、工作流编辑器 |

三个阶段完成后，工作台全部页面统一在 zinc 中性主题下：14px 卡片、1px 细边框、极轻阴影、muted 表头、等宽数字与 zinc 焦点环，亮/暗主题对比度满足 WCAG AA。

## 7. 未做项

- 线索收件箱已选筛选条件 chips：本阶段聚焦登录页与三个剩余页面，未改动线索收件箱结构，留作后续增强。
- Playwright 视觉回归基线截图集合：本阶段用 Playwright 截图做了人工自查，未将截图基线纳入仓库。
