# CF-208 / CF-210 前端可访问性与键盘交互基线

本文记录 CF-198/199/200/202/206/207 多轮 UI 改造之后的前端可访问性基线审计方法、结果、
已修复项与未修复项。

## 审计方法

1. **静态源码扫描**：检索地标、`h1`、表格表头、表单控件与 `aria-*` 属性；
   逐页确认 `app/(workspace)/**/page.tsx` 的标题结构。
2. **令牌对比度计算**：从 `apps/web/src/app/globals.css` 分别解析亮色与暗色语义令牌，
   按 WCAG 2.x 相对亮度公式计算对比度：
   `(L1 + 0.05) / (L2 + 0.05)`，正文/次要/按钮/链接等主要配对要求 `>= 4.5:1`。
   自动化测试：`apps/web/src/lib/theme/__tests__/tokens.test.ts`（覆盖 21 组配对）。
3. **组件与交互断言**：
   - 静态基线：`apps/web/src/app/__tests__/a11y-baseline.test.ts`
   - 交互基线：`apps/web/src/app/__tests__/a11y-interactions.test.tsx`
4. **CSS 规则断言**：`focus-visible` 轮廓、`prefers-reduced-motion` 降级规则。

## 检查清单与结果

| 检查项 | 结果 | 说明 |
| --- | --- | --- |
| 地标与标题层级 | 通过（已补） | 外壳含 `header` / `nav` / `main#main`；新增「跳到主要内容」跳转链接；每个受保护页面恰好一个 `h1` |
| 键盘可达与可见焦点 | 通过（已补） | 全局 `:focus-visible` 2px accent 轮廓；`skip-link` 聚焦时显示；不依赖 hover |
| 侧栏导航当前项 | 通过 | `aria-current="page"` |
| 设置标签页 | 通过 | `role=tablist/tab/tabpanel`、`aria-selected`、`aria-controls`、`aria-labelledby`、roving `tabIndex`、方向键/Home/End |
| 成员下拉与筛选控件 | 通过 | 使用原生 `<select>`，天然支持键盘；自带 label |
| 内联确认（自动化暂停、紧急出站暂停） | 通过（已补） | 确认区聚焦；Escape 取消并聚焦回触发按钮；「取消」同样归还焦点 |
| Toast | 通过（已补） | `aria-live="polite"`、`role=status/alert`、关闭按钮可读名称；新增 Escape 关闭 |
| 复制按钮 | 通过（已补） | 可读名称带上下文 label（如「复制 运行 ID」），图标 `aria-hidden` |
| 表格语义 | 通过（已补） | 所有 `th` 带 `scope="col"`，表格所在区域有可读名称 |
| 表单 label 与错误关联 | 部分通过（已补关键表单） | 备注表单与紧急暂停原因补充 `aria-invalid` / `aria-describedby`；评审覆盖表单原本已具备 |
| `prefers-reduced-motion` | 通过 | 全局关闭过渡/动画，spinner 单独降级 |
| 亮/暗对比度 ≥ WCAG AA 4.5:1 | 通过 | 见下 |

### 主要对比度实测（WCAG AA，阈值 4.5:1）

| 配对 | 亮色 | 暗色 |
| --- | --- | --- |
| 正文 `--text` / `--surface` | 15.62 | 14.38 |
| 次要文本 `--text-muted` / `--surface` | 5.83 | 7.79 |
| 次要文本 `--text-muted` / `--surface-muted` | 5.15 | 6.58 |
| 链接/强调 `--accent` / `--bg` | 5.80 | 7.87 |
| 链接/强调 `--accent` / `--surface` | 6.22 | 7.21 |
| 主按钮文字 `--on-accent` / `--accent` | 6.22 | 7.98 |
| 成功文本 `--success` / `--surface` | 6.52 | 8.77 |

（以上比值由 `tokens.test.ts` 自动断言；计算细节以测试实现为准。）

## 已修复项

1. 应用外壳新增跳转链接与 `skip-link` 样式（`app-shell.tsx`、`globals.css`、中英文 `common.skipToContent`）。
2. 自动化暂停内联确认：打开时聚焦确认区、Escape 取消、取消后焦点回到触发按钮（`automation-card.tsx`）。
3. 紧急出站暂停：Escape 取消并归还焦点；原因输入补充 `aria-invalid` / `aria-describedby`（`emergency-pause-section.tsx`）。
4. Toast 支持 Escape 关闭（`toast-provider.tsx`）。
5. 复制按钮可读名称包含上下文 `label`（`copy-button.tsx`）。
6. 线索备注表单错误与输入框关联（`lead-note-form.tsx`）。
7. 跟进策略、资格规则表格补齐 `th scope="col"`。
8. 对比度测试补充链接、次要文本强调底、成功文本等主要配对。

## 未修复项及理由

| 项 | 理由 |
| --- | --- |
| 设置页部分表单（团队邀请、webhook 端点、邮箱连接）仍以通用告警展示服务端错误，未逐字段 `aria-describedby` | 改动面较大且涉及服务端字段级错误映射，超出本轮最小修复范围；当前错误均以 `role="alert"` 可被读屏播报 |
| 未引入 axe-core / Playwright 自动化可访问性扫描 | 遵守不新增依赖与不改变既有测试栈的约束；已用静态扫描 + 对比度计算 + 组件断言建立基线 |
| 未做 200% 缩放与真实读屏软件人工实测 | 需要人工环境；建议在后续 UI 任务中补充 |
