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
