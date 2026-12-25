import path from "node:path";

import ts from "typescript";
import { describe, expect, it } from "vitest";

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
    if (entry.replace(/\\/g, "/").endsWith("/lib/i18n/translate.ts")) {
      continue;
    }
    output.push(entry);
  }
  return output;
}

/** 祖先链上是否存在函数/方法/getter 等「调用时才求值」的节点。 */
function insideDeferredScope(node: ts.Node): boolean {
  let current: ts.Node | undefined = node.parent;
  while (current) {
    if (
      ts.isFunctionDeclaration(current) ||
      ts.isFunctionExpression(current) ||
      ts.isArrowFunction(current) ||
      ts.isMethodDeclaration(current) ||
      ts.isGetAccessorDeclaration(current) ||
      ts.isSetAccessorDeclaration(current) ||
      ts.isConstructorDeclaration(current)
    ) {
      return true;
    }
    current = current.parent;
  }
  return false;
}

/**
 * 查找「模块顶层」的 ``tr(...)`` 调用。
 *
 * ``tr`` 读取的是模块级可变的 ``activeLocale``，在模块求值（导入）时调用会
 * 把当时的语言永久冻结下来——英文界面切换后仍显示中文（CF-211）。组件内应
 * 使用 ``useI18n()`` 的 ``t``；非组件模块应把 ``tr(...)`` 放进函数或 getter。
 */
function findModuleLevelTr(file: string): string[] {
  const content = ts.sys.readFile(file) ?? "";
  const source = ts.createSourceFile(
    file,
    content,
    ts.ScriptTarget.Latest,
    true,
    file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  );
  const hits: string[] = [];
  const visit = (node: ts.Node) => {
    if (
      ts.isCallExpression(node) &&
      ts.isIdentifier(node.expression) &&
      node.expression.text === "tr" &&
      !insideDeferredScope(node)
    ) {
      const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
      hits.push(`${path.relative(SOURCE_ROOT, file)}:${line + 1} ${node.getText(source).slice(0, 80)}`);
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return hits;
}

describe("i18n 回归：模块顶层不得调用 tr()（CF-211）", () => {
  it("非测试源码中不存在模块求值时求值的 tr() 调用", () => {
    const files = walkSourceFiles(SOURCE_ROOT);
    const hits = files.flatMap(findModuleLevelTr);
    expect(files.length).toBeGreaterThan(50);
    expect(hits).toEqual([]);
  });
});