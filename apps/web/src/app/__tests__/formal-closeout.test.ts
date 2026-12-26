import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

function collectSourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "__tests__" || entry === "node_modules") {
        return [];
      }
      return collectSourceFiles(full);
    }
    return /\.(ts|tsx|css)$/.test(entry) && !entry.endsWith(".test.ts") && !entry.endsWith(".test.tsx")
      ? [full]
      : [];
  });
}

/** 去掉注释，避免静态扫描命中文档性说明。 */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "");
}

const files = collectSourceFiles(webSrc);

describe("正式结项清理（CF-219）", () => {
  it("源码与样式中不再引用开发环境徽标、环境说明或旧版开发横幅", () => {
    const removedTokens = [
      "env-badge",
      "envBadge",
      "dev-banner",
      "devBannerTitle",
      "devBannerBody",
      "login-env-notes",
      "login-brand-env",
      "login-footnote",
      "environmentTitle",
      "environmentBody",
      "brandEnv",
    ];
    const hits: string[] = [];
    for (const file of files) {
      const text = readFileSync(file, "utf8");
      for (const token of removedTokens) {
        if (text.includes(token)) {
          hits.push(`${path.relative(webSrc, file)}: ${token}`);
        }
      }
    }
    expect(hits).toEqual([]);
  });

  it("面向用户的界面源码与字典不含开发环境/环境说明/mock/OD-17 等非正式字样", () => {
    const forbidden =
      /开发环境|开发模式|环境说明|本地开发|开发身份|mock|OD-\d+|演示|Development-mode|Environment notes|development identity|Local development/i;
    const hits: string[] = [];
    for (const file of files) {
      const relative = path.relative(webSrc, file).replace(/\\/g, "/");
      if (relative.endsWith(".css")) {
        continue;
      }
      const text = stripComments(readFileSync(file, "utf8"));
      text.split(/\r?\n/).forEach((line, index) => {
        if (forbidden.test(line)) {
          hits.push(`${relative}:${index + 1} ${line.trim().slice(0, 80)}`);
        }
      });
    }
    expect(hits).toEqual([]);
  });
});
