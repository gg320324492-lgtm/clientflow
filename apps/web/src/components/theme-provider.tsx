"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useSyncExternalStore } from "react";
import type { ReactNode } from "react";

import {
  THEME_STORAGE_KEY,
  applyThemeToDocument,
  getSystemTheme,
  nextThemePreference,
  readStoredTheme,
  resolveTheme,
  storeTheme,
  type ResolvedTheme,
  type ThemePreference,
} from "@/lib/theme/theme";

export interface ThemeContextValue {
  /** 用户偏好：light / dark / system。 */
  preference: ThemePreference;
  /** 当前实际生效的主题。 */
  resolved: ResolvedTheme;
  setPreference: (preference: ThemePreference) => void;
  /** 亮色 → 暗色 → 跟随系统 循环切换。 */
  cyclePreference: () => void;
}

const DARK_QUERY = "(prefers-color-scheme: dark)";

const ThemeContext = createContext<ThemeContextValue>({
  preference: "system",
  resolved: "light",
  setPreference: () => {},
  cyclePreference: () => {},
});

/* ---------- 偏好外部存储：localStorage + 跨标签页 storage 事件 ---------- */

const preferenceListeners = new Set<() => void>();

function emitPreferenceChange(): void {
  preferenceListeners.forEach((listener) => listener());
}

function subscribePreference(callback: () => void): () => void {
  if (typeof window === "undefined") {
    return () => {};
  }
  preferenceListeners.add(callback);
  const handleStorage = (event: StorageEvent) => {
    if (event.key === THEME_STORAGE_KEY || event.key === null) {
      callback();
    }
  };
  window.addEventListener("storage", handleStorage);
  return () => {
    preferenceListeners.delete(callback);
    window.removeEventListener("storage", handleStorage);
  };
}

function getPreferenceSnapshot(): ThemePreference {
  return readStoredTheme();
}

function getServerPreferenceSnapshot(): ThemePreference {
  return "system";
}

/* ---------- 系统配色外部存储：prefers-color-scheme ---------- */

function subscribeSystemTheme(callback: () => void): () => void {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {};
  }
  const media = window.matchMedia(DARK_QUERY);
  media.addEventListener?.("change", callback);
  return () => media.removeEventListener?.("change", callback);
}

function getSystemThemeSnapshot(): ResolvedTheme {
  return getSystemTheme();
}

function getServerSystemThemeSnapshot(): ResolvedTheme {
  return "light";
}

export interface ThemeProviderProps {
  children: ReactNode;
}

/** 主题切换过渡类的定时器（模块级，避免重复切换叠加多个定时器）。 */
let themeTransitionTimer: number | null = null;

/**
 * 主题上下文（CF-200）。
 *
 * 首屏闪烁由根布局内联脚本处理；Provider 负责读取持久化偏好、
 * 响应系统配色变化与跨标签页同步，并把选择写回 localStorage。
 */
export function ThemeProvider({ children }: ThemeProviderProps) {
  // 服务端快照固定为跟随系统，客户端挂载后再切换到本地偏好，避免水合不一致。
  const preference = useSyncExternalStore(
    subscribePreference,
    getPreferenceSnapshot,
    getServerPreferenceSnapshot,
  );
  const systemTheme = useSyncExternalStore(
    subscribeSystemTheme,
    getSystemThemeSnapshot,
    getServerSystemThemeSnapshot,
  );
  const resolved = resolveTheme(preference, systemTheme);

  const setPreference = useCallback((next: ThemePreference) => {
    // CF-210：切换瞬间给根元素挂短暂过渡类，让背景/文字色平滑过渡后移除。
    const root = typeof document !== "undefined" ? document.documentElement : null;
    const reduceMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (root && !reduceMotion) {
      root.classList.add("theme-transitioning");
      if (themeTransitionTimer !== null) {
        window.clearTimeout(themeTransitionTimer);
      }
      themeTransitionTimer = window.setTimeout(() => {
        root.classList.remove("theme-transitioning");
        themeTransitionTimer = null;
      }, 180);
    }
    storeTheme(next);
    emitPreferenceChange();
  }, []);

  const cyclePreference = useCallback(() => {
    setPreference(nextThemePreference(preference));
  }, [preference, setPreference]);

  // 同步 DOM 属性：data-theme、dark class 与 color-scheme。
  useEffect(() => {
    applyThemeToDocument(preference, document, systemTheme);
  }, [preference, systemTheme]);

  // 卸载时清理可能残留的过渡类与定时器。
  useEffect(
    () => () => {
      if (themeTransitionTimer !== null) {
        window.clearTimeout(themeTransitionTimer);
        themeTransitionTimer = null;
      }
      document.documentElement.classList.remove("theme-transitioning");
    },
    [],
  );

  const value = useMemo<ThemeContextValue>(
    () => ({ preference, resolved, setPreference, cyclePreference }),
    [preference, resolved, setPreference, cyclePreference],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
