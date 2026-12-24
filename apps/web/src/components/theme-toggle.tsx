"use client";

import type { ReactElement } from "react";

import { useTheme } from "@/components/theme-provider";
import { nextThemePreference, type ThemePreference } from "@/lib/theme/theme";

export const THEME_PREFERENCE_LABELS: Record<ThemePreference, string> = {
  light: "亮色",
  dark: "暗色",
  system: "跟随系统",
};

function ThemeIcon({ preference }: { preference: ThemePreference }): ReactElement {
  if (preference === "light") {
    return (
      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
      </svg>
    );
  }
  if (preference === "dark") {
    return (
      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="4" width="18" height="12" rx="2" />
      <path d="M8 20h8M12 16v4" />
    </svg>
  );
}

/**
 * 主题切换按钮（CF-200）：亮色 / 暗色 / 跟随系统 三态循环。
 * 图标 + 文字标签同时给出当前状态，下一项写入 title 作为提示。
 */
export function ThemeToggle() {
  const { preference, resolved, cyclePreference } = useTheme();
  const next = nextThemePreference(preference);
  const currentLabel = THEME_PREFERENCE_LABELS[preference];
  const nextLabel = THEME_PREFERENCE_LABELS[next];

  return (
    <button
      type="button"
      className="theme-toggle"
      onClick={cyclePreference}
      aria-label={`切换主题，当前：${currentLabel}`}
      title={`当前：${currentLabel}，点击切换到${nextLabel}`}
      data-theme-preference={preference}
      data-theme-resolved={resolved}
    >
      <ThemeIcon preference={preference} />
      <span className="theme-toggle-label">{currentLabel}</span>
    </button>
  );
}
