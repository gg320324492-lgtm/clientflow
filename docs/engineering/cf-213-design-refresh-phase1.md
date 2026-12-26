# CF-213 视觉升级 1/3：shadcn 中性主题（方案 B）设计系统

本阶段把底层设计语言整体切换为 **shadcn/ui · zinc 中性黑白**，交付一套自建控件原语、新应用外壳、分屏登录页与总览 2.0。只改 `apps/web` 与文档，不改后端、不动业务逻辑，不引入 Tailwind 或新 npm 依赖（保持纯 CSS + React）。

> **后续变更（CF-216 / CF-219）：** 本文记录的首版分屏登录页（含开发环境 pill、dev mock 提示、开发模式登录按钮）已由 CF-216 正式化、CF-219 清除环境说明并稳定布局；见 [cf-216-design-refresh-phase3.md](cf-216-design-refresh-phase3.md) 与 [cf-219-formal-closeout.md](cf-219-formal-closeout.md)。

---

## 1. 设计令牌 2.0

令牌位于 `apps/web/src/app/globals.css` 的 `:root`、`:root[data-theme="dark"]` 与 `prefers-color-scheme: dark` 三处（三处保持一致）。旧变量名全部保留并映射到 zinc 语义，避免大面积重写，未改结构的页面切换后立即呈现新的中性黑白外观。

### 1.1 亮色（`#hex`）

| 语义 | 旧变量名 | 新值 | 说明 |
|---|---|---|---|
| 背景 | `--bg` | `#ffffff` | 页面底色 |
| 卡片 | `--surface` | `#ffffff` | 卡片/输入表面 |
| 侧栏/弱面 | `--surface-muted` | `#f4f4f5` | zinc-100，侧栏/激活底 |
| 分隔线 | `--border` | `#e4e4e7` | zinc-200 |
| 强边框 | `--border-strong` | `#d4d4d8` | zinc-300 |
| 输入边框 | `--input-border` | `#a1a1aa` | zinc-400 |
| 正文 | `--text` | `#09090b` | zinc-950 |
| 次要文字 | `--text-muted` | `#63636b` | 在 `#f4f4f5` 上对比度 ≥ 4.5（从 zinc-500 微调加深） |
| 主色 | `--primary` / `--accent` | `#18181b` | 黑底白字主按钮 |
| 主色前景 | `--primary-foreground` / `--on-accent` | `#fafafa` | |
| 成功 | `--success` / `--success-surface` | `#15803d` / `#f0fdf4` | 文字色加深到 AA |
| 危险 | `--danger` / `--danger-surface` | `#b91c1c` / `#fef2f2` | 实心按钮 `--danger-solid: #dc2626` |
| 警告 | `--warning-text` / `--warning-surface` | `#a16207` / `#fefce8` | |
| 焦点环 | `--ring` / `--focus-ring` | `#a1a1aa` / `rgb(9 9 11 / 12%)` | 无彩色 |
| 阴影 | `--shadow` / `--overlay-shadow` | `0 1px 2px rgb(0 0 0 / 5%)` / `0 10px 30px -12px rgb(0 0 0 / 25%)` | 极轻 |

### 1.2 暗色

| 语义 | 新值 |
|---|---|
| `--bg` / `--surface` / `--sidebar` | `#0a0a0a` / `#171717` / `#111111` |
| `--surface-muted`（zinc-800） | `#262626` |
| `--border` / `--border-strong` / `--input-border` | `#2e2e2e` / `#3f3f46` / `#71717a` |
| `--text` / `--text-muted` | `#fafafa` / `#a1a1aa` |
| `--primary` / `--on-accent` | `#fafafa` / `#171717` |
| `--success` / `--success-surface` | `#4ade80` / `#052e16` |
| `--danger` / `--danger-surface` | `#f87171` / `#450a0a` |
| `--warning-text` / `--warning-surface` | `#facc15` / `#422006` |
| 阴影 | 暗色减弱：卡片无阴影，浮层 `0 10px 30px -12px rgb(0 0 0 / 60%)` |

暗色输入边框 `#71717a` 对 `#171717` 达到约 3.7:1（WCAG 1.4.11 非文本），且仍然低于正文对比度。

### 1.3 圆角、字体与字号

- 圆角：`--radius: 10px` 为基准，`--control-radius: 8px`（按钮/输入）、`--radius-card: 14px`（卡片）、`--radius-pill: 999px`（胶囊）。
- 字体：`Inter-Regular/Medium/Bold.ttf`（OFL）复制到 `apps/web/public/fonts/`，通过 `@font-face` 自托管（`font-display: swap`，无外链 CDN）。字体栈 `Inter, "Segoe UI", "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", system-ui, sans-serif`；数字列统一 `font-variant-numeric: tabular-nums`。
- 字号层级：h1 约 28–32px（`clamp(1.75rem, 1.5rem + 0.9vw, 2rem)`）、区块标题 16–18px、正文 14px（`--font-size-base: 0.875rem`）、辅助 12px。

`tokens.test.ts` 继续覆盖全部 AA 对比度配对与暗色输入边框断言，新配色全部通过。

---

## 2. 控件原语

位于 `apps/web/src/components/ui/`，纯 CSS + React，行为与 aria 参考 Radix Primitives。

| 原语 | 文件 | 关键能力 |
|---|---|---|
| Button | `ui/button.tsx` + `pending-button.tsx` | variants：`primary`（黑底白字）/ `secondary` / `outline` / `ghost` / `destructive`（`danger` 为兼容别名）；尺寸 `sm`/`md`、`icon`；`PendingButton` 提供 loading 态（spinner + `aria-busy` + 禁用）；`focus-visible` 环。 |
| Select | `ui/select.tsx` | `button[role=combobox]` + `ul[role=listbox]`；`aria-expanded` / `aria-controls` / `aria-activedescendant`；↑↓ Home End Enter Space Esc、typeahead、点击外部关闭、disabled、`aria-invalid`；隐藏 `input` 保留 `name/value` 表单行为。 |
| DatePicker / DateTimePicker | `ui/date-picker.tsx` | 文本输入 + 自定义日历弹层；保留 `YYYY-MM-DD` 与 `YYYY-MM-DDTHH:mm` 提交格式；方向键移动、PageUp/PageDown（Shift 切年）、Home/End、Enter 选中、Esc 关闭；今天 / 清除快捷操作；datetime 模式附带时间输入；月份与星期使用 `Intl` 跟随语言。 |
| Checkbox | `ui/checkbox.tsx` | 保留原生 `input[type=checkbox]` 语义、label 关联与 `indeterminate`（`aria-checked="mixed"`），外观由 CSS 绘制。 |
| Tooltip | `ui/tooltip.tsx` | `role="tooltip"` + `aria-describedby` 关联，悬停/聚焦显示，纯 CSS 显隐。 |
| CommandPalette | `ui/command-palette.tsx` | ⌘K / Ctrl+K 打开；导航到各页面 + 切换主题 + 切换中英文；↑↓ Enter Esc 与输入筛选；顶栏搜索入口可打开。 |

### 2.1 全站替换清单

- 原生 `<select>` → `Select`：线索筛选（资格状态、生命周期、负责人）、批量指派、线索详情负责人、活动筛选（状态、来源）、复核覆盖结论、团队角色（邀请 + 行内编辑）、邮件连接（供应商、区域）、字段映射版本、Webhook 端点（鉴权模式、幂等模式、绑定工作流、投递状态筛选、重新绑定）、工作流编辑器检查器选项与回滚版本。
- 原生 `<input type="date" / "datetime-local">` → `DatePicker` / `DateTimePicker`：线索筛选创建于之后/之前、活动筛选开始时间、复核队列进入队列时间、跟进策略生效时间。
- 原生 `<input type="checkbox">` → `Checkbox`：线索列表单行/全选（含部分选中）、工作区营业时间、编辑器布尔/多选字段。

测试辅助 `src/test-utils/__tests__/select.ts` 提供 `chooseOption` / `openSelectListbox`，既有 9 个测试文件的 `selectOptions` 用法已同步更新；新增 `components/ui/__tests__/primitives.test.tsx`（14 个用例）覆盖键盘、aria、受控值、typeahead、点击外部、indeterminate 与命令面板。

---

## 3. 新应用外壳与登录页

- `components/app-shell.tsx`：左侧边栏（CF logo + ClientFlow + 开发环境 pill；工作区卡 Demo Workspace + 角色；`AppNav` 分组导航：运营 / 自动化 / 系统，激活项 zinc-100 底 + 深色字，暗色 `#27272a` 底 + 白字；底部用户区：首字母头像 + 邮箱 + 退出登录；版本号由导航保留）。顶栏：全局搜索入口（展示 ⌘K / Ctrl K，打开命令面板）、通知铃铛（占位 + tooltip）、主题切换、语言切换、帮助（tooltip 提示快捷键）。保持 skip link、`banner` / `navigation` / `main` 地标与退出登录行为。
- `components/login-panel.tsx`：分屏版。左侧深色 zinc 品牌面板（品牌、产品要点三条、环境声明），右侧表单区（eyebrow、标题、说明、dev mock 提示、目标路径、开发模式登录按钮、主题/语言切换）；保留 `/auth/login` 完整跳转与 `next` 目标记录逻辑。登录页顶部重复的语言切换已移除。
- `styles`：`.login-shell` 在 ≤900px 折叠为单列，品牌要点隐藏；侧栏在 ≤960px 折叠为顶部横向导航；≤640px 顶栏压缩为图标按钮。
- i18n：`zh-CN` / `en-US` 同步新增命令面板、日历、外壳帮助与登录品牌文案键。

---

## 4. 总览 2.0

`overview-dashboard.tsx` 与样式按方案 B 重做：页头保留运营 eyebrow / 总览 h1 / 描述（字号与字距更新）；数据生成时间与统计窗口行使用等宽数字；KPI 卡改用 14px 圆角、1px 描边、中性图标底（状态类保留语义色）、32px 大数字、hover 轻微抬升（`translateY(-2px)` + `--elevation-2`）；需要关注条保留 CF-211 的正常/警示态；资格状态分布保留堆叠条与 6 项图例。数据逻辑、i18n 与测试保持不变。

---

## 5. 验证

- `cd apps/web && pnpm lint && pnpm typecheck && pnpm test && pnpm build` 全部通过（54 个测试文件 / 540 条测试，新增 14 条原语测试）。
- Playwright（Edge）对构建产物自查：登录页与总览的浅色 / 暗色 / 英文；线索页 Select 弹层与 DatePicker 日历弹层；命令面板；390 / 1280 宽度下水平溢出为 0（`scrollWidth - innerWidth <= 0`），控制台无错误。

---

## 6. 未做项与后续阶段

- 本阶段未重做其余页面（线索详情、复核、活动、自动化、设置、编辑器）的结构；它们已通过令牌映射获得中性外观，结构与密度精修留待阶段 2/3。
- 通知铃铛仅占位 + tooltip，未接后端通知数据；帮助按钮仅展示快捷键提示，无独立帮助面板。
- 后续阶段建议：
  1. **阶段 2**：线索收件箱 / 线索详情 / 复核队列 / 活动记录按新外壳重排工具栏、筛选区与表格密度，统一卡片与空态。
  2. **阶段 3**：自动化列表、设置各分区、工作流编辑器三栏与检查器视觉统一；捕获全局命令面板扩展（如最近访问、快捷操作）。
