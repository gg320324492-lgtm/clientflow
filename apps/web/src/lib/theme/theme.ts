/**
 * 亮暗主题的纯逻辑与持久化工具（CF-200）。
 *
 * 偏好分三态：亮色 / 暗色 / 跟随系统；实际生效的主题由 resolveTheme 计算。
 * 根布局内联脚本与 ThemeProvider 共享同一份 key 与解析规则，保证首屏无闪烁。
 */

export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "clientflow-theme";

const THEME_PREFERENCES: readonly ThemePreference[] = ["light", "dark", "system"];
const DARK_QUERY = "(prefers-color-scheme: dark)";

export function isThemePreference(value: unknown): value is ThemePreference {
  return typeof value === "string" && (THEME_PREFERENCES as readonly string[]).includes(value);
}

/** 读取本地持久化的主题偏好；非法值或存储不可用时回退到跟随系统。 */
export function readStoredTheme(storage?: Pick<Storage, "getItem">): ThemePreference {
  try {
    const target = storage ?? (typeof window !== "undefined" ? window.localStorage : undefined);
    const raw = target?.getItem(THEME_STORAGE_KEY);
    return isThemePreference(raw) ? raw : "system";
  } catch {
    return "system";
  }
}

/** 写入本地持久化的主题偏好；隐私模式等存储异常时静默忽略。 */
export function storeTheme(
  preference: ThemePreference,
  storage?: Pick<Storage, "setItem">,
): void {
  try {
    const target = storage ?? (typeof window !== "undefined" ? window.localStorage : undefined);
    target?.setItem(THEME_STORAGE_KEY, preference);
  } catch {
    // 存储不可用时仅本次会话生效，不阻塞切换。
  }
}

export function getSystemTheme(): ResolvedTheme {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return "light";
  }
  return window.matchMedia(DARK_QUERY).matches ? "dark" : "light";
}

export function resolveTheme(
  preference: ThemePreference,
  systemTheme: ResolvedTheme = getSystemTheme(),
): ResolvedTheme {
  return preference === "system" ? systemTheme : preference;
}

/** 按「亮色 → 暗色 → 跟随系统」循环。 */
export function nextThemePreference(preference: ThemePreference): ThemePreference {
  const index = THEME_PREFERENCES.indexOf(preference);
  return THEME_PREFERENCES[(index + 1) % THEME_PREFERENCES.length] ?? "light";
}

/**
 * 把生效主题写到 <html>：data-theme、dark class 与 color-scheme。
 * 返回解析后的实际主题，便于调用方同步状态。
 */
export function applyThemeToDocument(
  preference: ThemePreference,
  doc: Document = document,
  systemTheme: ResolvedTheme = getSystemTheme(),
): ResolvedTheme {
  const resolved = resolveTheme(preference, systemTheme);
  const root = doc.documentElement;
  root.dataset.theme = resolved;
  root.classList.toggle("dark", resolved === "dark");
  root.style.colorScheme = resolved;
  return resolved;
}

/**
 * 首屏内联脚本：在 React 水合前设置 data-theme / class="dark"，避免亮→暗闪烁。
 * 必须与上面的 key、解析规则保持一致。
 */
export const THEME_INIT_SCRIPT = `(function(){try{var k=${JSON.stringify(THEME_STORAGE_KEY)};var s=localStorage.getItem(k);var p=s==="light"||s==="dark"||s==="system"?s:"system";var d=p==="dark"||(p==="system"&&window.matchMedia&&window.matchMedia(${JSON.stringify(DARK_QUERY)}).matches);var r=document.documentElement;r.dataset.theme=d?"dark":"light";r.classList.toggle("dark",d);r.style.colorScheme=d?"dark":"light";}catch(e){}})();`;
