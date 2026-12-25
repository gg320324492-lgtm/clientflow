import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const enDir = path.join(webSrc, "lib/i18n/messages/en-US");

/**
 * 收集英文文案里以半角冒号结尾的标签 key。
 * - `：` 后已带尾随空格（`: `）的标签自带间距，无需 JSX 额外处理；
 * - 仍以半角冒号结尾（无空格）的标签在 JSX 拼接值时必须自带 `{" "}`。
 */
function collectColonKeys(): { all: Set<string>; strict: Set<string> } {
  const all = new Set<string>();
  const strict = new Set<string>();
  for (const file of readdirSync(enDir)) {
    if (!file.endsWith(".ts") || file === "index.ts") continue;
    const text = readFileSync(path.join(enDir, file), "utf8");
    for (const match of text.matchAll(/"([^"]+)"\s*:\s*"((?:[^"\\]|\\.)*)"/g)) {
      const key = match[1] ?? "";
      const value = match[2] ?? "";
      if (!/:\s*$/.test(value)) continue;
      all.add(key);
      if (value.endsWith(":")) strict.add(key);
    }
  }
  return { all, strict };
}

function collectTsx(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (entry === "node_modules" || entry === ".next" || entry === "__tests__") continue;
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) collectTsx(full, out);
    else if (entry.endsWith(".tsx")) out.push(full);
  }
  return out;
}

describe("英文冒号标签与值拼接必须带空格（CF-212）", () => {
  it("不存在 t(\"…:\") 直接拼接值/inline 元素且缺少空格的情况", () => {
    const { all, strict } = collectColonKeys();
    expect(all.size).toBeGreaterThan(0);

    const offenders: string[] = [];
    for (const file of collectTsx(path.join(webSrc, "app"))) {
      const text = readFileSync(file, "utf8");
      const pattern = /\bt\(\s*"([^"]+)"\s*\)\}\s*(?=(\S)([\s\S]{0,12}))/g;
      let match: RegExpExecArray | null;
      while ((match = pattern.exec(text))) {
        const key = match[1] ?? "";
        if (!strict.has(key)) continue;
        const first = match[2] ?? "";
        const ahead = match[3] ?? "";
        // 已有 {" "} 分隔；后续是闭合标签则没有值拼接。
        if (/^\{"\s*"\}/.test(first + ahead)) continue;
        if (first === "<" && ahead.startsWith("</")) continue;
        // 只有紧跟 {expr} 或 inline 元素时才需要空格。
        if (first !== "{" && first !== "<") continue;
        const line = text.slice(0, match.index).split("\n").length;
        offenders.push(`${path.relative(webSrc, file)}:${line} (${key})`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it("英文内联冒号标签统一以「冒号+空格」结尾", () => {
    const { all, strict } = collectColonKeys();
    expect(all.size).toBeGreaterThan(0);
    expect([...strict]).toEqual([]);
  });
});
