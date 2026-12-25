# CF-210 全站交互、反馈与动效深度升级（底层全面）

- Issue: [#521](https://github.com/gg320324492-lgtm/clientflow/issues/521)
- 范围：仅 `apps/web` 前端与文档；不改后端、不改信息架构与既有文案含义、不引入第三方动画库。
- 目标：先把动效令牌、共享反馈原语与 CSS 基础规则收敛成统一体系，再让全部页面受益。

## 1. 底层基础层

### 1.1 动效令牌体系

在 `apps/web/src/app/globals.css` 的 `:root` 中新增统一令牌，原有 `--transition-fast` 改为引用新令牌，既有语义配色与对比度保持不变。

| 令牌 | 值 | 用途 |
| --- | --- | --- |
| `--motion-duration-fast` | `120ms` | 按压、颜色、边框等即时反馈 |
| `--motion-duration-base` | `180ms` | 卡片抬升、Toast 进出场、主题切换、面板淡入 |
| `--motion-duration-slow` | `260ms` | 较大的展开/收起与长距离位移 |
| `--motion-ease-standard` | `cubic-bezier(0.2, 0, 0, 1)` | 默认缓动 |
| `--motion-ease-enter` | `cubic-bezier(0, 0, 0.2, 1)` | 进入动画 |
| `--motion-ease-exit` | `cubic-bezier(0.4, 0, 1, 1)` | 退出动画 |
| `--transition-fast` | `var(--motion-duration-fast) var(--motion-ease-standard)` | 兼容既有引用 |
| `--transition-base` | `var(--motion-duration-base) var(--motion-ease-standard)` | 统一基础过渡 |
| `--elevation-1/2/3` | 3 级阴影 | 卡片悬停与浮层 |
| `--z-header` / `--z-toast` / `--z-skip-link` | `30` / `60` / `1000` | 层级统一 |

### 1.2 减少动效全局规则

原先分散在 3 处的 `@media (prefers-reduced-motion: reduce)` 合并为文件末尾唯一入口：

- `*`、`::before`、`::after` 的过渡/动画时长趋近 0（`0.01ms !important`），延迟归零、迭代次数为 1、`scroll-behavior: auto`；
- 显式关闭 spinner、骨架 shimmer、刷新条、Toast 进出场与进度条、页面淡入、路由骨架、内联确认、校验错误、复制成功等动画；
- 主题切换过渡类 `theme-transitioning` 直接跳过；
- 卡片 hover 位移取消。

### 1.3 CSS 基础层去重/收口

- 删除前期多处重复的 `.button-primary` / `.button-ghost` / `.button-danger` 定义（原约 604 / 1048 / 3124 行附近），保留 CF-207 的 Primary / Secondary / Ghost / Danger 四级统一规则作为单一定义源。
- 登录页按钮的紧凑内边距改为 `.login-page .button-primary` 作用域覆盖，视觉结果不变。
- CF-210 新增规则全部放在文件末尾独立分区，不改动 CF-206 的滚动条槽位、设置标签盒模型与断点。

### 1.4 共享反馈原语

- `apps/web/src/components/pending-button.tsx`：`PendingButton`，统一 pending 形态（spinner + 文案 + `disabled` + `aria-busy`，按钮宽度稳定、支持 `ref` 透传与 `variant`）。
- `apps/web/src/components/async-state.tsx`：新增可复用的 `Spinner` 与 `SkeletonLines`，`LoadingState` 改为复用两者。
- 已接入 `PendingButton` 的异步操作（覆盖线索、复核、活动、自动化、设置、团队、工作流编辑器）：
  - 线索：收件箱「加载更多」、批量分配、详情分配、添加备注
  - 复核：人工覆盖表单
  - 活动：运行列表「加载更多」、步骤复核（继续/终止）、重试预览刷新
  - 自动化：卡片暂停/恢复、紧急出站暂停/恢复、内联确认
  - 设置：Webhook 表单提交、工作区设置、跟进策略创建、一次性凭据表单、团队邀请
  - 工作流编辑器：保存草稿、发布确认、回滚确认
  - 登录页登录/重定向按钮

### 1.5 主题切换过渡

`apps/web/src/components/theme-provider.tsx` 在切换偏好时给 `document.documentElement` 临时挂 `theme-transitioning` 类（约 180ms 后移除）；检测到 `prefers-reduced-motion: reduce` 时跳过。CSS 对该类下的背景、边框、文字、填充色做平滑过渡。

## 2. 点击与动态交互

### 2.1 按压 / 悬停 / Focus

- 四级按钮新增 `:active:not(:disabled)` 1px 下压反馈与统一 `:focus-visible` 焦点环（引用 `--focus-ring`）。
- 总览 KPI 卡片、复核卡片、自动化卡片 hover 抬升（`--elevation-2`，位移 2px，不夸张且减少动效时取消）。
- 活动/线索/团队/映射表格行统一 hover 背景过渡；侧栏导航激活指示条与 hover 过渡；链接颜色过渡。
- 全局 `:focus-visible` 统一使用 `--accent` 焦点环。

### 2.2 Toast 升级

`apps/web/src/components/toast-provider.tsx` 与对应 CSS：

- 进入：`toast-in` 淡入 + 上移 + 轻微缩放；
- 离开：先切到 `toast-leaving`（淡出 + 右移），约 180ms 后再从状态卸载；
- 悬停暂停：`mouseenter` 暂停计时并记录剩余时长，`mouseleave` 从剩余时长继续；进度条同时由 CSS `animation-play-state: paused` 暂停；
- 最多同时显示 4 条，溢出时最早一条进入离场态后卸载；
- 保留 `aria-live="polite"`、`role="status"/"alert"`、可读关闭按钮与 Escape 全部关闭。

### 2.3 微交互

- 内联确认（自动化暂停、紧急出站暂停）、复核详情、Webhook 投递记录折叠区出现时使用 `reveal-down` 过渡（不改变布局尺寸）；
- 复制按钮成功态对勾颜色过渡 + `copy-pop` 弹出动画；
- 表单校验错误 `.field-error` 以淡入 + 轻微位移出现，仅动画透明度/位移，不引起布局跳动。

### 2.4 列表刷新不闪屏

线索收件箱、复核队列、活动记录：

- 首次加载仍使用骨架屏；
- 筛选/分页/刷新导致请求键变化时，保留上一次成功数据并包裹在 `is-refreshing`（半透明 + 禁止交互）中，同时显示顶部细进度条 `refresh-bar` 与屏幕阅读器 `role="status"` 的「正在刷新…」；
- 新数据到达后以 `data-fade-in` 淡入；
- 筛选切换完成后滚动列表区域到顶部并把焦点移回列表容器（`tabIndex={-1}`），URL 同步行为保持不变。
- 新增 i18n 文案 `common.refreshing`、`common.updated` 同步写入 `zh-CN` 与 `en-US`。

### 2.5 路由级加载反馈

- 新增 `apps/web/src/app/(workspace)/loading.tsx` 与 `components/route-loading.tsx`：路由切换时展示与页面骨架一致的 `route-skeleton`，带 `role="status"`、`aria-busy="true"` 与隐藏文本；
- 新增 `apps/web/src/app/(workspace)/template.tsx`：页面切换淡入容器 `page-enter`（不改布局盒模型）；
- 设置标签切换时仅对会变化的描述文本加 `data-fade-in`，面板节点保持复用、高度稳定（不破坏 CF-206 的滚动位置稳定性）。

### 2.6 表单与操作反馈闭环

- 所有接入 `PendingButton` 的表单在提交中显示 spinner + pending 文案、禁用按钮并挂 `aria-busy`，成功/失败反馈沿用既有 toast / 内联提示与可重试错误组件；
- 校验失败时把焦点移到第一个错误字段：添加备注（textarea）、复核覆盖（下拉或理由输入框）；
- Enter 提交仍由原生 `<form onSubmit>` 驱动，`type="submit"` 与 pending 禁用逻辑一致。

## 3. 测试

新增/更新的测试：

- `apps/web/src/app/__tests__/motion-system.test.ts`（静态断言）：动效令牌存在与取值、按钮规则单一定义源、减少动效唯一入口且覆盖新动效、按压/卡片/Toast/刷新态/主题过渡/loading.tsx/template.tsx 与列表刷新态接入。
- `apps/web/src/components/__tests__/pending-button.test.tsx`：pending 形态（spinner、disabled、aria-busy）与非 pending 可点击、样式类。
- `apps/web/src/components/__tests__/toast-motion.test.tsx`：离场动画结束后再卸载；悬停暂停计时、移出继续倒计时。
- 更新 `apps/web/src/app/__tests__/layout-css.test.ts`：按钮统一规则断言改为四级按钮单一定义源。

既有测试（对比度、a11y 基线、布局 CSS、i18n 字典完整性与零硬编码中文扫描等）保持通过。

## 4. 未做项与原因

- **所有表单的「成功提示」统一改造**：部分设置页原本已有内联成功提示或 toast，个别只依赖数据刷新；本轮以 pending 形态与校验焦点闭环为主，未统一改写全部文案与提示位置，避免改变既有交互含义。
- **内联确认的收缩（收起）动画**：收起后组件直接卸载，纯 CSS 无法对已卸载节点做过渡；已为展开态提供进入过渡。取消确认后焦点回到触发按钮的既有行为保持不变。
- **刷新类按钮「已更新」短暂提示**：已新增 `common.updated` 文案备用，但列表刷新由 URL 驱动且顶部刷新条已给出状态，未逐按钮增加短暂文案，避免重复播报。
- **Webhook 表单校验的焦点定位**：该表单字段较多且依赖展开面板，本轮优先覆盖备注与复核两个高频表单。
