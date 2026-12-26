import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { messages as en } from "@/lib/i18n/messages/en-US/auth";
import { messages as zh } from "@/lib/i18n/messages/zh-CN/auth";

const webSrc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const css = readFileSync(path.join(webSrc, "app/globals.css"), "utf8");
const loginPanel = readFileSync(path.join(webSrc, "components/login-panel.tsx"), "utf8");

describe("视觉升级 3/3（CF-216）", () => {
  it("登录页使用稳健的深 zinc 渐变品牌面而非纯黑大块，并带网格纹理", () => {
    expect(css).toContain("linear-gradient(155deg, #1b1b1f 0%, #111113 48%, #09090b 100%)");
    expect(css).toContain(".login-brand-panel::before");
    expect(css).toContain("mask-image: radial-gradient(ellipse 80% 70% at 28% 26%");
  });

  it("登录页保留主题与语言切换，不再包含环境说明或开发环境徽标（CF-219）", () => {
    expect(loginPanel).toContain("<ThemeToggle />");
    expect(loginPanel).toContain("<LanguageSwitcher />");
    expect(loginPanel).not.toContain("login-env-notes");
    expect(loginPanel).not.toContain("<details");
    expect(loginPanel).not.toContain("env-badge");
    expect(loginPanel).not.toContain("dev-banner");
    expect(loginPanel).not.toContain("login-brand-env");
  });

  it("登录页中英文文案同步且不含口号式旧文案", () => {
    const keys = [
      "auth.login.title",
      "auth.login.lead",
      "auth.login.submit",
      "auth.login.brandEyebrow",
      "auth.login.brandHeadline",
      "auth.login.brandPointLeads",
      "auth.login.brandPointReviews",
      "auth.login.brandPointAutomation",
      "auth.login.brandCopyright",
    ] as const;
    for (const key of keys) {
      expect(zh[key], key).toBeTruthy();
      expect(en[key], key).toBeTruthy();
    }
    expect(zh["auth.login.brandHeadline"]).toBe("CRM 之上的 AI 线索运营层");
    expect(en["auth.login.brandHeadline"]).toBe("The AI lead operations layer above your CRM");
    expect(zh["auth.login.submit"]).toBe("登录工作台");
    expect(en["auth.login.submit"]).toBe("Sign in to workspace");
    for (const removed of [
      "auth.login.brandEnv",
      "auth.login.environmentTitle",
      "auth.login.devBannerTitle",
      "auth.login.devBannerBody",
      "auth.login.footnote",
    ]) {
      expect(zh[removed], removed).toBeUndefined();
      expect(en[removed], removed).toBeUndefined();
    }
  });

  it("设置标签栏为下划线选中态并保持 sticky", () => {
    expect(css).toContain(".settings-tablist {\n  position: sticky;\n  top: 56px;");
    expect(css).toContain('border-bottom-color: var(--text);');
  });

  it("自动化、紧急暂停与编辑器均有 CF-216 主题区块", () => {
    expect(css).toContain(".page-automations .emergency-pause-section");
    expect(css).toContain(".page-workflow-editor .editor-canvas-surface");
    expect(css).toContain(".page-workflow-editor .editor-node-selected");
    expect(css).toContain(".page-workflow-editor .editor-palette-item");
  });
});
