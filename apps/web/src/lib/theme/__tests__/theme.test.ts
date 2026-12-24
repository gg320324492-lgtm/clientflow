import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  THEME_INIT_SCRIPT,
  THEME_STORAGE_KEY,
  applyThemeToDocument,
  getSystemTheme,
  isThemePreference,
  nextThemePreference,
  readStoredTheme,
  resolveTheme,
  storeTheme,
} from "@/lib/theme/theme";

function mockMatchMedia(matches: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
}

describe("theme 纯逻辑", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
    document.documentElement.classList.remove("dark");
    document.documentElement.style.colorScheme = "";
    mockMatchMedia(false);
  });

  it("校验三态偏好", () => {
    expect(isThemePreference("light")).toBe(true);
    expect(isThemePreference("dark")).toBe(true);
    expect(isThemePreference("system")).toBe(true);
    expect(isThemePreference("blue")).toBe(false);
    expect(isThemePreference(null)).toBe(false);
  });

  it("无存储或非法值时回退到跟随系统", () => {
    expect(readStoredTheme()).toBe("system");
    window.localStorage.setItem(THEME_STORAGE_KEY, "invalid");
    expect(readStoredTheme()).toBe("system");
  });

  it("存储读写往返，存储异常时不抛出", () => {
    storeTheme("dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(readStoredTheme()).toBe("dark");

    const broken = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(readStoredTheme(broken)).toBe("system");
    expect(() => storeTheme("light", broken)).not.toThrow();
  });

  it("system 解析为系统配色，显式偏好覆盖系统", () => {
    expect(resolveTheme("system", "dark")).toBe("dark");
    expect(resolveTheme("system", "light")).toBe("light");
    expect(resolveTheme("light", "dark")).toBe("light");
    expect(resolveTheme("dark", "light")).toBe("dark");
  });

  it("读取系统偏好", () => {
    mockMatchMedia(true);
    expect(getSystemTheme()).toBe("dark");
    mockMatchMedia(false);
    expect(getSystemTheme()).toBe("light");
  });

  it("三态按亮色 → 暗色 → 跟随系统循环", () => {
    expect(nextThemePreference("light")).toBe("dark");
    expect(nextThemePreference("dark")).toBe("system");
    expect(nextThemePreference("system")).toBe("light");
  });

  it("将生效主题写入 html 的 data-theme、dark class 与 color-scheme", () => {
    mockMatchMedia(false);
    expect(applyThemeToDocument("dark")).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.style.colorScheme).toBe("dark");

    expect(applyThemeToDocument("light")).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.style.colorScheme).toBe("light");

    mockMatchMedia(true);
    expect(applyThemeToDocument("system")).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("首屏内联脚本与工具使用同一 key，并能在文档中执行", () => {
    expect(THEME_INIT_SCRIPT).toContain(THEME_STORAGE_KEY);
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");
    mockMatchMedia(false);
    // 模拟浏览器在首屏执行内联脚本。
    new Function(THEME_INIT_SCRIPT)();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });
});
