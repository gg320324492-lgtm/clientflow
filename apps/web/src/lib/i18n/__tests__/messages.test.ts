import path from "node:path";

import ts from "typescript";
import { describe, expect, it } from "vitest";

import { LOCALES } from "@/lib/i18n/locales";
import { enUSMessages } from "@/lib/i18n/messages/en-US";
import { zhCNMessages } from "@/lib/i18n/messages/zh-CN";
import { formatDateTime, interpolate, translate } from "@/lib/i18n/translate";

const DICTIONARIES = {
  "zh-CN": zhCNMessages,
  "en-US": enUSMessages,
} as const;

function placeholdersOf(value: string): string[] {
  return [...value.matchAll(/\{(\w+)\}/g)].map((match) => match[1] ?? "").sort();
}

describe("i18n 字典完整性", () => {
  it("支持中文与英文两种语言", () => {
    expect([...LOCALES]).toEqual(["zh-CN", "en-US"]);
  });

  it("两语言 key 集合完全一致且无重复聚合冲突", () => {
    const zhKeys = Object.keys(zhCNMessages).sort();
    const enKeys = Object.keys(enUSMessages).sort();
    expect(zhKeys.length).toBeGreaterThan(100);
    expect(enKeys).toEqual(zhKeys);
  });

  it("所有文案非空且占位符在两语言中一致", () => {
    for (const locale of LOCALES) {
      const entries = Object.entries(DICTIONARIES[locale]);
      const empty = entries.filter(([, value]) => value.trim().length === 0);
      expect(empty, `${locale} 存在空文案`).toEqual([]);
    }

    for (const key of Object.keys(zhCNMessages)) {
      const zh = zhCNMessages[key] ?? "";
      const en = enUSMessages[key] ?? "";
      expect(placeholdersOf(en), `占位符不一致：${key}`).toEqual(placeholdersOf(zh));
    }
  });

  it("面向用户的文案不含开发环境/环境说明/mock/OD-17 等非正式字样（CF-219）", () => {
    const forbidden =
      /开发环境|开发模式|环境说明|本地开发|开发身份|mock|OD-\d+|演示|Development-mode|Environment notes|development identity|Local development/i;
    for (const locale of LOCALES) {
      const hits = Object.entries(DICTIONARIES[locale]).filter(([, value]) => forbidden.test(value));
      expect(hits, `${locale} 存在非正式文案`).toEqual([]);
    }
    for (const removed of [
      "common.envBadge",
      "auth.login.devBannerTitle",
      "auth.login.devBannerBody",
      "auth.login.footnote",
      "auth.login.brandEnv",
      "auth.login.environmentTitle",
    ]) {
      expect(zhCNMessages[removed], removed).toBeUndefined();
      expect(enUSMessages[removed], removed).toBeUndefined();
    }
  });

  it("translate 按语言返回对应文案并支持占位符回退", () => {
    expect(translate("zh-CN", "common.loading")).toBe("正在加载…");
    expect(translate("en-US", "common.loading")).toBe("Loading…");
    expect(interpolate("HTTP {status}", { status: 500 })).toBe("HTTP 500");
    expect(interpolate("HTTP {status}")).toBe("HTTP {status}");
    expect(translate("en-US", "missing.key")).toBe("missing.key");
  });

  it("全站日期时间默认格式统一且不显示秒（CF-209）", () => {
    const sample = "2026-12-24T10:25:00Z";
    const zh = formatDateTime(sample, "zh-CN");
    const en = formatDateTime(sample, "en-US");
    expect(zh).toMatch(/^2026年1?2月2?4日 \d{2}:\d{2}$/);
    expect(en).toMatch(/^Dec 2?4, 2026, \d{2}:\d{2}$/);
    expect(zh).not.toMatch(/\d{2}:\d{2}:\d{2}/);
    expect(en).not.toMatch(/\d{2}:\d{2}:\d{2}/);
    expect(formatDateTime("not-a-date", "zh-CN")).toBe("not-a-date");
  });
});

const SOURCE_ROOT = path.resolve(import.meta.dirname, "../../..");

function walkSourceFiles(dir: string): string[] {
  const output: string[] = [];
  for (const entry of ts.sys.readDirectory(dir, [".ts", ".tsx"])) {
    if (entry.includes("__tests__") || entry.endsWith(".test.ts") || entry.endsWith(".test.tsx")) {
      continue;
    }
    if (entry.replace(/\\/g, "/").includes("/lib/i18n/messages/")) {
      continue;
    }
    output.push(entry);
  }
  return output;
}

/** 扫描非注释 AST 节点中的中文（字符串、模板、JSX 文本），字典文件与测试除外。 */
function findHardcodedCjk(file: string): string[] {
  const content = ts.sys.readFile(file) ?? "";
  const source = ts.createSourceFile(file, content, ts.ScriptTarget.Latest, true, file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const hits: string[] = [];
  const check = (node: ts.Node, kind: string) => {
    const text = node.getText(source);
    if (/[\u4e00-\u9fff]/.test(text)) {
      const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
      hits.push(`${path.relative(SOURCE_ROOT, file)}:${line + 1} (${kind}) ${text.slice(0, 60)}`);
    }
  };
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      if (!ts.isImportDeclaration(node.parent) && !ts.isExportDeclaration(node.parent)) {
        check(node, "string");
      }
    } else if (ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
      check(node, "template");
    } else if (ts.isJsxText(node)) {
      check(node, "jsx-text");
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return hits;
}

describe("零硬编码中文界面字符串", () => {
  it("apps/web/src 非测试源码中无中文字符串/模板/JSX 文本", () => {
    const files = walkSourceFiles(SOURCE_ROOT);
    const hits = files.flatMap(findHardcodedCjk);
    expect(files.length).toBeGreaterThan(50);
    expect(hits).toEqual([]);
  });

});
