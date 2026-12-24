"use client";

import type { ReactElement } from "react";

import { useI18n } from "@/components/i18n-provider";
import { useTheme } from "@/components/theme-provider";
import { interpolate } from "@/lib/i18n/translate";
import { nextThemePreference, type ThemePreference } from "@/lib/theme/theme";

const THEME_PREFERENCE_KEYS: Record<ThemePreference, string> = {
  light: "common.theme.light",
  dark: "common.theme.dark",
  system: "common.theme.system",
};

export function themePreferenceLabel(
  preference: ThemePreference,
  translate: (key: string) => string,
): string {
  return translate(THEME_PREFERENCE_KEYS[preference]);
}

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
  const { t } = useI18n();
  const next = nextThemePreference(preference);
  const currentLabel = themePreferenceLabel(preference, t);
  const nextLabel = themePreferenceLabel(next, t);

  return (
    <button
      type="button"
      className="theme-toggle"
      onClick={cyclePreference}
      aria-label={interpolate(t("common.theme.switchAria"), { current: currentLabel })}
      title={interpolate(t("common.theme.switchTitle"), { current: currentLabel, next: nextLabel })}
      data-theme-preference={preference}
      data-theme-resolved={resolved}
    >
      <ThemeIcon preference={preference} />
      <span className="theme-toggle-label">{currentLabel}</span>
    </button>
  );
}
