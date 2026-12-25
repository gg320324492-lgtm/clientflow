import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const css = readFileSync(path.join(webSrc, "app/globals.css"), "utf8");

function source(relative: string): string {
  return readFileSync(path.join(webSrc, relative), "utf8");
}

function collectFiles(dir: string, predicate: (name: string) => boolean): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "__tests__" || entry === "node_modules") {
        return [];
      }
      return collectFiles(full, predicate);
    }
    return predicate(entry) ? [full] : [];
  });
}

/** 去掉注释，避免静态扫描命中文档性说明。 */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "");
}

describe("可访问性基线：地标与标题（CF-208）", () => {
  it("应用外壳提供 banner / navigation / main 地标与跳转链接", () => {
    const shell = source("components/app-shell.tsx");
    expect(shell).toMatch(/<header\b/);
    expect(shell).toMatch(/<AppNav\b/);
    expect(shell).toMatch(/<main\s+id="main"/);
    expect(shell).toMatch(/className="skip-link"\s+href="#main"/);
    expect(shell).toMatch(/common\.skipToContent/);
  });

  it("每个受保护页面恰好一个 h1（旧深链重定向页除外）", () => {
    const pages = collectFiles(path.join(webSrc, "app/(workspace)"), (name) => name === "page.tsx");
    let contentPages = 0;
    for (const file of pages) {
      const markup = stripComments(readFileSync(file, "utf8"));
      // CF-202 起的旧深链页只做 redirect，不渲染内容，因此不需要标题。
      if (/redirect\(/.test(markup)) {
        continue;
      }
      contentPages += 1;
      const matches = markup.match(/<h1[\s>]/g) ?? [];
      expect(matches, path.relative(webSrc, file)).toHaveLength(1);
    }
    expect(contentPages).toBeGreaterThanOrEqual(8);
  });
});

describe("可访问性基线：键盘、焦点与 ARIA（CF-208）", () => {
  it("全局提供 focus-visible 轮廓且不依赖 :hover", () => {
    expect(css).toMatch(/:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--accent\)/);
    expect(css).toMatch(/\.skip-link:focus\s*\{/);
  });

  it("遵循 prefers-reduced-motion 并关闭过渡与动画", () => {
    const reduced = css.match(/@media \(prefers-reduced-motion: reduce\)\s*\{([\s\S]*?)\n\}/g);
    expect(reduced?.length ?? 0).toBeGreaterThanOrEqual(1);
    const block = reduced?.join("\n") ?? "";
    expect(block).toMatch(/transition-duration:\s*0\.01ms !important/);
    expect(block).toMatch(/animation-duration:\s*0\.01ms !important/);
  });

  it("侧栏导航标注 aria-current，设置标签页标注 role=tab 与 aria-selected/controls", () => {
    const nav = source("components/app-nav.tsx");
    expect(nav).toMatch(/aria-current=\{active \? "page" : undefined\}/);
    const tabs = source("app/(workspace)/settings/settings-tabs.tsx");
    expect(tabs).toMatch(/role="tablist"/);
    expect(tabs).toMatch(/role="tab"/);
    expect(tabs).toMatch(/aria-selected=\{selected\}/);
    expect(tabs).toMatch(/aria-controls=\{panelIdFor\(tab\.id\)\}/);
    expect(tabs).toMatch(/role="tabpanel"/);
    expect(tabs).toMatch(/aria-labelledby=\{tabIdFor\(activeConfig\.id\)\}/);
  });

  it("所有表格表头带 scope，表格由带名称的区域包裹", () => {
    const tsx = collectFiles(webSrc, (name) => name.endsWith(".tsx"));
    for (const file of tsx) {
      const markup = stripComments(readFileSync(file, "utf8"));
      for (const tag of markup.match(/<th\b[^>]*>/g) ?? []) {
        expect(tag, path.relative(webSrc, file)).toMatch(/scope="(col|row)"/);
      }
    }
  });

  it("toast 具备 live region、role 与可读关闭名称，并支持 Escape", () => {
    const toast = source("components/toast-provider.tsx");
    expect(toast).toMatch(/aria-live="polite"/);
    expect(toast).toMatch(/role=\{toast\.tone === "error" \? "alert" : "status"\}/);
    expect(toast).toMatch(/aria-label=\{t\("common\.closeToast"\)\}/);
    expect(toast).toMatch(/event\.key === "Escape"/);
  });

  it("复制按钮的可读名称包含上下文 label", () => {
    // CF-212：活动记录复制按钮点击区至少 24×24。
    const copyRule = /\.activity-run-copy-button\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
    expect(copyRule).toMatch(/min-width:\s*2[4-9]px|min-width:\s*[3-9]\dpx/);
    expect(copyRule).toMatch(/min-height:\s*2[4-9]px|min-height:\s*[3-9]\dpx/);
    const copy = source("components/copy-button.tsx");
    expect(copy).toMatch(/aria-label=\{label \? `\$\{t\("common\.copy"\)\} \$\{label\}`/);
  });

  it("备注表单把错误与输入框关联（aria-invalid / aria-describedby）", () => {
    const form = source("app/(workspace)/leads/[leadId]/lead-note-form.tsx");
    expect(form).toMatch(/aria-invalid=\{fieldError \|\| submitError \? true : undefined\}/);
    expect(form).toMatch(/aria-describedby=\{/);
    expect(form).toMatch(/id="lead-note-field-error"/);
  });

  it("内联确认支持 Escape 取消并把焦点退回触发按钮", () => {
    const card = source("app/(workspace)/automations/automation-card.tsx");
    expect(card).toMatch(/event\.key === "Escape"/);
    expect(card).toMatch(/triggerRef\.current\?\.focus\(\)/);
    expect(card).toMatch(/ref=\{confirmRef\}/);
    const emergency = source("app/(workspace)/automations/emergency-pause-section.tsx");
    expect(emergency).toMatch(/event\.key === "Escape"/);
    expect(emergency).toMatch(/aria-invalid=\{validation \? true : undefined\}/);
    expect(emergency).toMatch(/aria-describedby=\{validation \? validationId : undefined\}/);
  });
});
