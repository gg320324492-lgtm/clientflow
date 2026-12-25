import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const css = readFileSync(path.join(webSrc, "app/globals.css"), "utf8");
const shell = readFileSync(path.join(webSrc, "components/app-shell.tsx"), "utf8");

describe("视觉升级 2/3（CF-215）", () => {
  it("顶栏铃铛与帮助的 Tooltip 改为向下弹出，且带右对齐定位", () => {
    const placementCount = shell.match(/placement="bottom"/g)?.length ?? 0;
    expect(placementCount).toBeGreaterThanOrEqual(2);
    expect(css).toMatch(/\.app-header \.ui-tooltip-content\s*\{[^}]*right:\s*0/);
    expect(css).toMatch(
      /\.app-header \.ui-tooltip-bottom \.ui-tooltip-content\s*\{[^}]*top:\s*calc\(100% \+ 6px\)/,
    );
  });

  it("四个页面共用新的筛选工具栏与卡片视觉", () => {
    expect(css).toMatch(/CF-215 视觉升级 2\/3/);
    expect(css).toMatch(/\.lead-filter-form\s*\{[^}]*border-radius:\s*var\(--radius-card\)/);
    expect(css).toMatch(/\.detail-card\s*\{[^}]*border-radius:\s*var\(--radius-card\)/);
    expect(css).toMatch(/\.review-item\s*\{[^}]*border-radius:\s*var\(--radius-card\)/);
    expect(css).toMatch(/\.activity-run-row\s*\{[^}]*border-radius:\s*var\(--radius-card\)/);
    expect(css).toMatch(/\.run-section\s*\{[^}]*border-radius:\s*var\(--radius-card\)/);
  });

  it("批量指派条为浮动操作条并保持可点击层级", () => {
    expect(css).toMatch(/\.bulk-assignment-bar\s*\{[^}]*position:\s*sticky/);
    expect(css).toMatch(/\.bulk-assignment-bar\s*\{[^}]*background:\s*var\(--primary\)/);
  });
});
