import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const css = readFileSync(path.join(webSrc, "app/globals.css"), "utf8");

function ruleBody(selectorPattern: RegExp): string {
  const match = selectorPattern.exec(css);
  expect(match, `找不到规则：${selectorPattern}`).not.toBeNull();
  return css.slice(match!.index, css.indexOf("}", match!.index) + 1);
}

describe("动效令牌体系（CF-210）", () => {
  it(":root 定义统一时长、缓动、抬升与层级令牌", () => {
    for (const token of [
      "--motion-duration-fast",
      "--motion-duration-base",
      "--motion-duration-slow",
      "--motion-ease-standard",
      "--motion-ease-enter",
      "--motion-ease-exit",
      "--transition-base",
      "--elevation-1",
      "--elevation-2",
      "--z-toast",
    ]) {
      expect(css).toMatch(new RegExp(`${token}:`));
    }
    expect(css).toMatch(/--motion-duration-fast:\s*120ms/);
    expect(css).toMatch(/--motion-duration-base:\s*180ms/);
    expect(css).toMatch(/--motion-duration-slow:\s*260ms/);
    expect(css).toMatch(/--motion-ease-standard:\s*cubic-bezier\(/);
  });

  it("基础按钮规则收敛为单一定义源，消除同名重复定义", () => {
    const definitions = css.match(/^\.button-primary\s*\{/gm) ?? [];
    expect(definitions.length).toBe(1);
    // .button-danger 同时出现在共享基类选择器组中，因此统计其 hover 规则唯一定义。
    expect(css.match(/^\.button-danger:hover:not\(:disabled\)\s*\{/gm)?.length).toBe(1);
  });

  it("减少动效规则收敛为唯一入口并覆盖新动效", () => {
    const reduced = css.match(/@media \(prefers-reduced-motion:\s*reduce\)/g) ?? [];
    expect(reduced.length).toBe(1);
    const match = /@media \(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*)$/.exec(css);
    expect(match).not.toBeNull();
    const block = match![1]!;
    expect(block).toMatch(/transition-duration:\s*0\.01ms\s*!important/);
    expect(block).toMatch(/animation-duration:\s*0\.01ms\s*!important/);
    for (const selector of [
      ".button-spinner",
      ".skeleton-line",
      ".toast",
      ".toast-progress",
      ".refresh-bar::after",
      ".route-skeleton",
      ".theme-transitioning",
    ]) {
      expect(block, `减少动效规则未覆盖 ${selector}`).toContain(selector);
    }
  });

  it("按钮按下、卡片抬升、Toast 与刷新态均有基础规则", () => {
    expect(css).toMatch(/\.button-primary:active:not\(:disabled\)/);
    expect(css).toMatch(/\.overview-metric:hover[\s\S]*?box-shadow:\s*var\(--elevation-2\)/);
    expect(css).toMatch(/\.toast-leaving\s*\{/);
    expect(css).toMatch(/\.toast-progress\s*\{/);
    expect(css).toMatch(/\.is-refreshing\s*\{/);
    expect(css).toMatch(/\.refresh-bar\s*\{/);
    expect(css).toMatch(/\.theme-transitioning/);
    expect(ruleBody(/\.button-spinner\s*\{/)).toMatch(/animation:\s*spin/);
  });

  it("工作区提供路由级 loading.tsx 与页面切换过渡", () => {
    expect(existsSync(path.join(webSrc, "app/(workspace)/loading.tsx"))).toBe(true);
    expect(existsSync(path.join(webSrc, "app/(workspace)/template.tsx"))).toBe(true);
    const loading = readFileSync(path.join(webSrc, "components/route-loading.tsx"), "utf8");
    expect(loading).toMatch(/role="status"/);
    expect(loading).toMatch(/aria-busy="true"/);
    expect(css).toMatch(/\.route-loading\s*\{/);
    expect(css).toMatch(/\.page-enter\s*\{/);
  });
});

describe("列表刷新不闪屏（CF-210）", () => {
  it("线索、复核与活动列表接入刷新态而非整块退回骨架", () => {
    for (const relative of [
      "app/(workspace)/leads/leads-inbox.tsx",
      "app/(workspace)/reviews/review-queue.tsx",
      "app/(workspace)/activity/activity-feed.tsx",
    ]) {
      const source = readFileSync(path.join(webSrc, relative), "utf8");
      expect(source, relative).toContain("refresh-bar");
      expect(source, relative).toContain("is-refreshing");
      expect(source, relative).toContain("common.refreshing");
      expect(source, relative).toContain("data-fade-in");
    }
  });
});
