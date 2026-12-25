import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const css = readFileSync(path.resolve(import.meta.dirname, "../../../app/globals.css"), "utf8");

function extractBlock(selectorPattern: RegExp): Record<string, string> {
  const match = selectorPattern.exec(css);
  if (!match) {
    throw new Error(`未找到 CSS 块：${selectorPattern}`);
  }
  const tokens: Record<string, string> = {};
  for (const [, name, value] of match[1]!.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    tokens[name!] = value!.trim();
  }
  return tokens;
}

const light = extractBlock(/:root\s*\{([\s\S]*?)\n\}/);
const dark = extractBlock(/:root\[data-theme="dark"\],\s*:root\.dark\s*\{([\s\S]*?)\n\}/);

function luminance(hex: string): number {
  const value = hex.replace("#", "");
  const channels = [0, 2, 4].map((start) => Number.parseInt(value.slice(start, start + 2), 16) / 255);
  const [r = 0, g = 0, b = 0] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(foreground: string, background: string): number {
  const sorted = [luminance(foreground), luminance(background)].sort((x, y) => y - x);
  const a = sorted[0] ?? 1;
  const b = sorted[1] ?? 0;
  return (a + 0.05) / (b + 0.05);
}

const PAIRS: [string, string][] = [
  ["--text", "--bg"],
  ["--text", "--surface"],
  ["--text", "--surface-muted"],
  ["--text-muted", "--bg"],
  ["--text-muted", "--surface"],
  ["--text-muted", "--surface-muted"],
  // 链接与主按钮/次要文本配对（CF-208 a11y 基线）
  ["--accent", "--bg"],
  ["--accent", "--surface"],
  ["--accent", "--surface-muted"],
  ["--accent-strong", "--surface"],
  ["--success", "--surface"],
  ["--success", "--bg"],
  ["--on-accent", "--accent"],
  ["--on-accent", "--accent-strong"],
  ["--accent-strong", "--accent-surface"],
  ["--success", "--success-surface"],
  ["--warning-text", "--warning-surface"],
  ["--danger", "--danger-surface"],
  ["--danger-text", "--danger-surface"],
  ["--on-danger", "--danger-solid"],
  ["--neutral-text", "--neutral-surface"],
];

describe.each([
  ["亮色", light],
  ["暗色", dark],
])("%s主题令牌", (_name, tokens) => {
  it("包含全部核心语义令牌", () => {
    for (const key of [
      "--bg",
      "--surface",
      "--surface-muted",
      "--border",
      "--text",
      "--text-muted",
      "--accent",
      "--success",
      "--warning-surface",
      "--danger",
      "--shadow",
    ]) {
      expect(tokens[key], key).toBeTruthy();
    }
  });

  it.each(PAIRS)("%s 在 %s 上对比度达到 WCAG AA（>= 4.5）", (foreground, background) => {
    const fg = tokens[foreground];
    const bg = tokens[background];
    expect(fg).toMatch(/^#[0-9a-f]{6}$/i);
    expect(bg).toMatch(/^#[0-9a-f]{6}$/i);
    expect(contrast(fg!, bg!)).toBeGreaterThanOrEqual(4.5);
  });
});

describe("输入框边框令牌（CF-211）", () => {
  it("亮暗主题都定义独立的输入框边框，暗色对 surface 达到 WCAG 非文本 3:1 且比通用边框更亮", () => {
    expect(light["--input-border"]).toMatch(/^#[0-9a-f]{6}$/i);
    expect(dark["--input-border"]).toMatch(/^#[0-9a-f]{6}$/i);
    // 暗色输入框（含时间输入）边框需要清晰可辨：对 surface ≥ 3:1（WCAG 1.4.11 非文本）。
    expect(contrast(dark["--input-border"]!, dark["--surface"]!)).toBeGreaterThanOrEqual(3);
    // 比原先沿用的通用边框（约 1.6:1）明显提亮一档。
    expect(contrast(dark["--input-border"]!, dark["--surface"]!)).toBeGreaterThan(
      contrast(dark["--border"]!, dark["--surface"]!),
    );
    // 但不刺眼：仍低于正文文字的对比水平。
    expect(contrast(dark["--input-border"]!, dark["--surface"]!)).toBeLessThan(
      contrast(dark["--text"]!, dark["--surface"]!),
    );
  });
});

describe("globals.css 容器选择器", () => {
  it("不再使用亮色硬编码白底或浅色背景", () => {
    const withoutTokens = css.replace(/--[\w-]+:\s*[^;]+;/g, "");
    expect(withoutTokens).not.toMatch(/#(?:fff|ffffff)\b/i);
  });
});
