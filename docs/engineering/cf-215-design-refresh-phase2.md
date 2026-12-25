# CF-215 视觉升级 2/3：线索收件箱 / 线索详情 / 复核队列 / 活动记录（含运行详情）

本阶段延续 CF-213 的方案 B · shadcn/ui 中性黑白（zinc）设计系统，把「线索收件箱、线索详情、复核队列、活动记录与运行详情」四个页面从「令牌映射换色」推进到结构级视觉精修，并修复顶栏铃铛 / 帮助 Tooltip 超出视口顶部的问题。只改 `apps/web` 与文档，不改后端、不动业务逻辑与路由 / 查询参数，不引入新依赖。

---

## 1. P1 修复：顶栏 Tooltip 溢出视口顶部

**现象**：悬停或键盘聚焦右上角铃铛与帮助「?」时，气泡向上弹出，顶部被窗口裁掉。

**根因**：`apps/web/src/components/app-shell.tsx` 中两个 `<Tooltip>` 未传 `placement`，默认 `"top"`；`.ui-tooltip-top .ui-tooltip-content` 的 `bottom: calc(100% + 6px)` 在视口最顶部的顶栏上必然越界。`.app-header .ui-tooltip-content` 只做了右对齐，没有改方向。

**修复**：
- `app-shell.tsx`：铃铛与帮助的 `<Tooltip>` 改为 `placement="bottom"`。
- `globals.css`：新增 `.app-header .ui-tooltip-bottom .ui-tooltip-content` 规则，`top: calc(100% + 6px); bottom: auto;`，隐藏态 `translateY(-4px)` 从上方滑入，显示态 `translateY(0)`；右对齐继续由 `.app-header .ui-tooltip-content { left: auto; right: 0 }` 承担，两者兼容。
- 测试：
  - `components/ui/__tests__/primitives.test.tsx`：断言默认 `ui-tooltip-top` 与 `placement="bottom"` → `ui-tooltip-bottom`。
  - `components/__tests__/app-shell.test.tsx`：断言顶栏全部 Tooltip 均为 `ui-tooltip-bottom`。
  - 新增 `app/__tests__/design-refresh-phase2.test.ts` 静态断言 CSS 规则。

## 2. 四页结构级视觉精修

统一的视觉语言（追加在 `globals.css` 末尾的 CF-215 区块）：

- 卡片 14px 圆角（`--radius-card`）、1px 细边框（`--border`）、去除重阴影，只在交互态使用 `--elevation-1/2`；
- 表头 muted 小字 + `--surface-muted` 底、行 hover 切到 `--surface-muted`、行高 14px 纵向内边距；
- 输入框 / Select / DatePicker 统一 36px 高、8px 圆角、`--border-strong` 边框与锌灰 focus ring；
- 徽标统一胶囊圆角与中等字重，保留原有语义色（资格 / 生命周期 / 运行状态 / CRM 状态）；
- 数字（时间、计数、耗时、UUID）统一 `font-variant-numeric: tabular-nums`。

### 2.1 线索收件箱（`apps/web/src/app/(workspace)/leads/`）

- 筛选工具栏：卡片化 14px 圆角、紧凑 12/14 间距、标签改为中等字重小字、输入框焦点环一致；主按钮（黑底）与 ghost 清除按钮层级沿用原结构。
- 列表：`.lead-list-wrap` 包成带细边框与极轻阴影的表格卡；表头 muted、行 hover 高亮、联系人次要信息缩到 xs 级；空态 / 错误态卡片化并居中。
- 批量指派条（`lead-bulk-assignment-bar`）：改为底部吸附的黑底浮动操作条（`position: sticky`，随 `--primary` 在暗色下自动反转），内含主 / ghost 按钮、Select 与错误文案反色处理。
- 分页 / 已到末页 / 列表元信息统一为 muted 小字与等宽数字。

### 2.2 线索详情（`apps/web/src/app/(workspace)/leads/[leadId]/`）

- 页头返回链接改为 muted 小字；概览卡与四张状态卡统一新卡片样式，**保留 CF-212 的左右两列 detail-row 布局与 CF-211 的四列 / 2×2 / 单列断点**（未改动 `.detail-grid-status` 规则与 `.detail-row` 网格定义，仅调整间距与字号）。
- 卡片头增加底部细分隔线；来源标签（自动 / 人工）统一胶囊样式。
- 负责人指派、资格抽取重试、添加备注表单：输入框 / 文本域统一边框、圆角与焦点环；备注成功与提示文案层级收敛。
- 活动时间线：增加轻量节点环（首条高亮为主色）+ 1px 连接线，事件类型 semi-bold，负载区域做成浅底小卡。

### 2.3 复核队列（`apps/web/src/app/(workspace)/reviews/`）

- 筛选栏复用统一筛选工具栏样式（来源与进入队列时间起止已为 Select / DateTimePicker，样式自动对齐）。
- 队列项卡片：新卡片圆角与 hover 边框；展开后的 `.review-item-detail` 使用细边框分隔与浅底；理由项、覆盖表单（`.review-override`）卡片化。
- 成功提示条（`review-success`）、只读横幅、空态 / 加载态卡片化。

### 2.4 活动记录与运行详情（`apps/web/src/app/(workspace)/activity/`）

- 活动记录：筛选栏统一；运行卡片去阴影 + hover 轻抬升 + focus ring，元数据区用虚线分隔，UUID / 时间 / 耗时等宽数字，查看详情链接 hover 下划线。
- 运行详情：`.run-section`、`.run-step`、`.run-attempt` 统一新卡片层级；步骤输出 `<details>` 头部 hover 浅底、输出值为等宽小字；复核面板（`.run-timeline-review`）与重试预览（`.run-retry`）卡片化；保留 CF-211 的长 ID 跨 2 列规则与所有现有功能。

## 3. 测试

- 新增：`app/__tests__/design-refresh-phase2.test.ts`（顶栏 Tooltip 向下 + 右对齐 CSS、四页卡片样式、批量指派条浮动样式）。
- 更新：`components/__tests__/app-shell.test.tsx`、`components/ui/__tests__/primitives.test.tsx`。
- 命令：`cd apps/web && pnpm lint && pnpm typecheck && pnpm test && pnpm build`（lint 0 error、typecheck 通过、55 个测试文件 / 545 个测试全部通过、build 成功）。

## 4. 剩余事项与阶段 3 计划

本卡未新增筛选条件 chips（任务中为可选项），现有筛选表单与 URL 驱动逻辑保持不变。建议阶段 3：

1. 设置 / 自动化页面按方案 B 做结构级重设计（与总览 2.0 的卡片 / 表单语言统一）；
2. 收件箱筛选条件 chips + 清除单项（需新增双语字典与测试）；
3. 表格排序 / 列宽拖动等高级交互（需后端或查询参数配合，另立卡评估）；
4. 全站暗色对比度与焦点顺序复核，补一轮视觉回归截图基线。
