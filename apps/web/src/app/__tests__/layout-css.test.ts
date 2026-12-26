import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const css = readFileSync(path.join(webSrc, "app/globals.css"), "utf8");

/** 取某个选择器规则块的声明体，用于断言关键布局属性。 */
function ruleBody(selectorPattern: RegExp): string {
  const match = selectorPattern.exec(css);
  expect(match, `找不到规则：${selectorPattern}`).not.toBeNull();
  return css.slice(match!.index, css.indexOf("}", match!.index) + 1);
}

function collectPageFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "__tests__" || entry === "node_modules") {
        return [];
      }
      return collectPageFiles(full);
    }
    return entry === "page.tsx" ? [full] : [];
  });
}

describe("全局布局 CSS（CF-199）", () => {
  it("页面容器按档位居中，而不是靠每页硬编码宽度", () => {
    const base = ruleBody(/\.page,\s*\.page-container\s*\{/);
    expect(base).toMatch(/width:\s*100%/);
    expect(base).toMatch(/margin-inline:\s*auto/);

    expect(css).toMatch(/--page-max-width-default:\s*\d+px/);
    expect(css).toMatch(/--page-max-width-wide:\s*\d+px/);
    expect(css).toMatch(/--page-max-width-xl:\s*\d+px/);
    expect(ruleBody(/\.page-container-default\s*\{/)).toMatch(
      /max-width:\s*var\(--page-max-width-default\)/,
    );
    expect(ruleBody(/\.page-container-wide\s*\{/)).toMatch(
      /max-width:\s*var\(--page-max-width-wide\)/,
    );
    expect(ruleBody(/\.page-container-xl\s*\{/)).toMatch(
      /max-width:\s*var\(--page-max-width-xl\)/,
    );

    for (const pageClass of [
      "page-leads",
      "page-lead-detail",
      "page-reviews",
      "page-activity",
      "page-run-detail",
      "page-settings",
      "page-automations",
      "page-workflow-editor",
    ]) {
      expect(css).not.toMatch(new RegExp(`\\.${pageClass}\\s*\\{[^}]*max-width`));
    }
  });

  it("应用外壳使用侧边栏变量与统一内容区留白", () => {
    expect(ruleBody(/\.app-body\s*\{/)).toMatch(/var\(--sidebar-width\)/);
    expect(ruleBody(/\.app-main\s*\{/)).toMatch(/var\(--content-gutter\)/);
  });

  it("定义清晰的响应式断点", () => {
    for (const breakpoint of [1080, 960, 800, 640]) {
      expect(css).toContain(`@media (max-width: ${breakpoint}px)`);
    }

    const mobileShell = css.slice(css.indexOf("@media (max-width: 960px)"));
    expect(mobileShell).toMatch(/\.app-body\s*\{\s*grid-template-columns:\s*1fr;/);
    expect(mobileShell).toMatch(/\.app-nav ul\s*\{[^}]*flex-direction:\s*row;/);
  });

  it("窄屏下栅格与表格可收缩或横向滚动", () => {
    expect(ruleBody(/\.filter-grid\s*\{/)).toMatch(/minmax\(min\(180px,\s*100%\),\s*1fr\)/);
    expect(ruleBody(/\.detail-grid\s*\{/)).toMatch(/minmax\(min\(320px,\s*100%\),\s*1fr\)/);
    expect(ruleBody(/\.overview-metric-grid\s*\{/)).toMatch(
      /minmax\(min\(240px,\s*100%\),\s*1fr\)/,
    );
    expect(ruleBody(/\.table-scroll\s*\{/)).toMatch(/overflow-x:\s*auto/);
    expect(ruleBody(/\.lead-row-link\s*\{/)).not.toMatch(/minmax\((?:1[0-9]{2}|2[0-9]{2})px/);
  });

  it("长标识符与账号邮箱可截断或换行", () => {
    expect(ruleBody(/\.account-email\s*\{/)).toMatch(/text-overflow:\s*ellipsis/);
    expect(ruleBody(/\.lead-contact-name,\s*\.lead-company,\s*\.lead-source,\s*\.lead-subtle\s*\{/)).toMatch(
      /text-overflow:\s*ellipsis/,
    );
    expect(ruleBody(/^code\s*\{/m)).toMatch(/overflow-wrap:\s*anywhere/);
  });
});

describe("外壳分组、按钮分级与数据展示（CF-207）", () => {
  it("侧边栏按分组呈现并带当前项强调条", () => {
    expect(ruleBody(/\.app-nav-group-label\s*\{/)).toMatch(/text-transform:\s*uppercase/);
    expect(ruleBody(/\.app-nav-link::before\s*\{/)).toMatch(/background:\s*var\(--accent\)/);
    const active = ruleBody(/\.app-nav-link\.is-active::before\s*\{/);
    expect(active).toMatch(/opacity:\s*1/);
  });

  it("按钮具备 Primary / Secondary / Ghost / Danger 四级与 pending 态", () => {
    for (const cls of ["button-primary", "button-secondary", "button-ghost", "button-danger"]) {
      expect(css).toMatch(new RegExp(`\\.${cls}[\\s,{:]`));
    }
    expect(css).toMatch(/\.button-secondary\s*\{[^}]*border-color:\s*var\(--border\)/);
    expect(css).toMatch(/\.button-danger\s*\{[^}]*background:\s*var\(--danger-solid\)/);
    expect(css).toMatch(/\.button-pending\s*\{/);
  });

  it("宽屏容器档位放宽，筛选控件高度统一", () => {
    expect(css).toMatch(/--page-max-width-default:\s*1120px/);
    expect(css).toMatch(/--page-max-width-wide:\s*1320px/);
    expect(css).toMatch(/--page-max-width-xl:\s*1480px/);
    expect(ruleBody(/\.filter-field input:focus-visible,\s*\.filter-field select:focus-visible\s*\{/)).toMatch(
      /box-shadow:/,
    );
  });

  it("活动记录使用缩略 ID 网格与错误码条件展示", () => {
    expect(css).toMatch(/\.activity-run-meta-grid\s*\{/);
    // CF-211：复制按钮与各自 ID 值同行并排。
    expect(css).toMatch(/\.activity-run-copy-button\s*\{/);
    expect(css).toMatch(/\.activity-run-meta-value\s*\{/);
    expect(css).toMatch(/\.activity-pager-count\s*\{/);
  });

  it("设置标签栏改为下划线式且不改变选中态盒模型", () => {
    const selected = ruleBody(/\.settings-tab\[aria-selected="true"\]\s*\{/);
    expect(selected).not.toMatch(/font-weight:/);
    expect(selected).not.toMatch(/padding:/);
    expect(css).toMatch(/\.settings-tab\[aria-selected="true"\]::after\s*\{/);
  });

  it("列表页脚统一居中，运行概览长 ID 跨 2 列（CF-211）", () => {
    expect(ruleBody(/\.leads-pager\s*\{/)).toMatch(/justify-content:\s*center/);
    expect(ruleBody(/\.review-pager\s*\{/)).toMatch(/justify-content:\s*center/);
    const activityPagers = [...css.matchAll(/\.activity-pager\s*\{([^}]*)\}/g)].map(
      (match) => match[1] ?? "",
    );
    expect(activityPagers.length).toBeGreaterThan(0);
    for (const body of activityPagers) {
      expect(body).toMatch(/justify-content:\s*center/);
    }
    expect(ruleBody(/\.run-definition-grid\s*>\s*\.run-definition-wide\s*\{/)).toMatch(
      /grid-column:\s*span 2/,
    );
    expect(css).toMatch(/\.detail-grid-status\s*\{[^}]*repeat\(4,\s*minmax\(0,\s*1fr\)\)/);
  });

  it("线索概览保持左右键值对，状态卡叠放规则只作用于直接子状态卡（CF-212）", () => {
    // 状态卡内的键值对才上下叠放，且必须限定在 `.detail-grid-status > .detail-card` 直接子卡里。
    const stacked = ruleBody(/\.detail-grid-status\s*>\s*\.detail-card\s+\.detail-row\s*\{/);
    expect(stacked).toMatch(/grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    // 不允许存在未限定直接子卡片的后代选择器（会误伤 `.detail-span-full` 里的线索概览）。
    expect(css).not.toMatch(/\.detail-grid-status\s+\.detail-row\b/);
    expect(css).not.toMatch(/\.detail-grid-status\s+(?!>\s*\.detail-card)[^{]*\.detail-row\b/);
    // 概览行的标签列仍是左右并排的 minmax(120px, 180px) 结构。
    expect(css).toMatch(/\.detail-row\s*\{[^}]*grid-template-columns:\s*minmax\(120px,\s*180px\)\s+minmax\(0,\s*1fr\)/);
  });

  it("空态含图标，加载态使用骨架屏，并支持 reduced-motion", () => {
    expect(css).toMatch(/\.state-icon\s*\{/);
    expect(css).toMatch(/\.skeleton-line\s*\{/);
    expect(css).toMatch(/skeleton-shimmer/);
    expect(css).toMatch(/\.toast-viewport\s*\{/);
    expect(css).toMatch(/\.copy-button\s*\{/);
  });

  it("窄屏下导航保持横向可用且为分组留出滚动", () => {
    const tail = css.slice(css.indexOf("/* ---------- 窄屏适配 ---------- */"));
    expect(tail).toMatch(/\.app-nav\s*\{[^}]*flex-direction:\s*row;/s);
    expect(tail).toMatch(/\.app-nav-group\s*\{[^}]*flex:\s*none;/s);
  });
});

describe("登录页布局稳定与正式化（CF-219）", () => {
  it("登录页容器铺满视口，不再居中收缩出边距", () => {
    const page = ruleBody(/\.login-page\s*\{/);
    expect(page).toMatch(/display:\s*block/);
    expect(page).toMatch(/padding:\s*0/);
    expect(page).not.toMatch(/place-items:\s*center/);
  });

  it("登录分栏使用固定比例左列，右列内容变化不影响品牌区宽度", () => {
    const shell = ruleBody(/\.login-shell\s*\{/);
    expect(shell).toMatch(/grid-template-columns:\s*minmax\(420px,\s*46%\)\s+minmax\(0,\s*1fr\)/);
    expect(shell).toMatch(/width:\s*100%/);
    expect(ruleBody(/\.login-panel\s*\{/)).toMatch(/min-width:\s*0/);
    expect(css).not.toMatch(
      /\.login-shell\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+minmax\(0,\s*1\.\d+fr\)/,
    );
  });

  it("窄屏断点回落为单列", () => {
    const mobile = css.slice(css.indexOf("@media (max-width: 900px)"));
    expect(mobile).toMatch(/\.login-shell\s*\{\s*grid-template-columns:\s*minmax\(0,\s*1fr\);/);
  });

  it("已删除开发环境徽标与环境说明相关样式", () => {
    for (const selector of [
      ".env-badge",
      ".dev-banner",
      ".login-env-notes",
      ".login-brand-env",
      ".login-footnote",
      ".login-card .login-brand",
    ]) {
      expect(css, selector).not.toContain(selector);
    }
  });
});

describe("工作区页面统一使用 PageContainer（CF-199）", () => {
  // 仅做旧深链重定向的页面不渲染布局，由重定向目标页统一使用 PageContainer。
  const pageFiles = collectPageFiles(path.join(webSrc, "app", "(workspace)")).filter(
    (file) => !readFileSync(file, "utf8").includes("redirect("),
  );

  it("至少覆盖总览、线索、复核、活动、自动化与设置页", () => {
    expect(pageFiles.length).toBeGreaterThanOrEqual(9);
  });

  it.each(pageFiles.map((file) => [path.relative(webSrc, file), file] as const))(
    "%s 使用 PageContainer 而非手写 page 容器",
    (_name, file) => {
      const source = readFileSync(file, "utf8");
      expect(source).toContain("<PageContainer");
      expect(source).toContain("</PageContainer>");
      expect(source).not.toMatch(/<section className="page /);
    },
  );
});

describe("布局稳定性与视觉令牌（CF-206）", () => {
  it("文档根节点预留滚动条槽位，并提供旧浏览器回退", () => {
    expect(ruleBody(/\nhtml\s*\{/)).toMatch(/scrollbar-gutter:\s*stable/);
    expect(css).toMatch(/@supports not \(scrollbar-gutter:\s*stable\)/);
    expect(css.slice(css.indexOf("@supports not (scrollbar-gutter"))).toMatch(
      /html\s*\{\s*overflow-y:\s*scroll;/,
    );
  });

  it("设置标签选中态不改变盒模型尺寸", () => {
    const tab = ruleBody(/\.settings-tab\s*\{/);
    expect(tab).toMatch(/border:\s*1px solid transparent/);
    expect(tab).toMatch(/font-weight:\s*var\(--weight-semibold\)/);

    const selected = ruleBody(/\.settings-tab\[aria-selected="true"\]\s*\{/);
    expect(selected).not.toMatch(/font-weight:/);
    expect(selected).not.toMatch(/padding:/);
    expect(selected).not.toMatch(/border-width:/);
  });

  it("设置标签栏可横向滚动而不撑宽页面", () => {
    const tablist = ruleBody(/\.settings-tablist\s*\{/);
    expect(tablist).toMatch(/max-width:\s*100%/);
    expect(tablist).toMatch(/overflow-x:\s*auto/);
    expect(tablist).toMatch(/overscroll-behavior-inline:\s*contain/);
    expect(ruleBody(/\.settings-tabs\s*\{/)).toMatch(/min-width:\s*0/);
  });

  it("设置面板有保底高度，短内容标签不让页面高度骤降", () => {
    expect(css).toMatch(/--settings-panel-min-height:\s*\d+px/);
    const panel = ruleBody(/\.settings-tab-panel\s*\{/);
    expect(panel).toMatch(/min-height:\s*var\(--settings-panel-min-height\)/);
  });

  it("顶栏动态文案控件使用稳定宽度，切换语言/主题不推动布局", () => {
    expect(css).toMatch(/--theme-toggle-width:\s*\d+px/);
    expect(css).toMatch(/--locale-button-width:\s*\d+px/);
    expect(ruleBody(/\.theme-toggle\s*\{/)).toMatch(/min-width:\s*var\(--theme-toggle-width\)/);
    expect(ruleBody(/\.locale-switcher-button\s*\{/)).toMatch(
      /min-width:\s*var\(--locale-button-width\)/,
    );
    expect(ruleBody(/\.theme-toggle\s*\{/)).toMatch(/white-space:\s*nowrap/);
    expect(ruleBody(/\.locale-switcher-button\s*\{/)).toMatch(/font-weight:\s*var\(--weight-semibold\)/);
  });

  it("定义统一的排版、间距与控件令牌", () => {
    for (const token of [
      "--font-size-xs",
      "--font-size-sm",
      "--font-size-base",
      "--font-size-md",
      "--font-size-lg",
      "--font-size-xl",
      "--font-size-2xl",
      "--leading-tight",
      "--leading-snug",
      "--leading-normal",
      "--space-1",
      "--space-2",
      "--space-3",
      "--space-4",
      "--space-5",
      "--space-6",
      "--space-8",
      "--control-height",
      "--control-radius",
    ]) {
      expect(css).toContain(`${token}:`);
    }
  });

  it("主/次/幽灵/危险按钮共享统一的最小高度、圆角与焦点样式（CF-210 单一来源）", () => {
    const group = ruleBody(/\.button-primary,\s*\.button-secondary,\s*\.button-ghost,\s*\.button-danger\s*\{/);
    expect(group).toMatch(/min-height:\s*var\(--control-height\)/);
    expect(group).toMatch(/border-radius:\s*var\(--control-radius\)/);
    expect(css).toMatch(
      /\.button-primary:focus-visible,\s*\.button-secondary:focus-visible,\s*\.button-ghost:focus-visible,\s*\.button-danger:focus-visible/,
    );
  });

  it("数字列使用等宽数字，表格行有悬停反馈", () => {
    expect(css).toMatch(/\.overview-metric-value[\s\S]*?font-variant-numeric:\s*tabular-nums/);
    expect(css).toMatch(/\.integration-mapping-table tbody tr:hover\s*\{\s*background:\s*var\(--surface-muted\)/);
  });

  it("遵循减少动效偏好", () => {
    expect(css).toMatch(/@media \(prefers-reduced-motion:\s*reduce\)[\s\S]*?transition-duration:\s*0\.01ms/);
  });
});
