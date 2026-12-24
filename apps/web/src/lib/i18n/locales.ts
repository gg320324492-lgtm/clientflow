/** 界面支持的语言与其元数据。 */
export const LOCALES = ["zh-CN", "en-US"] as const;

export type Locale = (typeof LOCALES)[number];

export const DEFAULT_LOCALE: Locale = "zh-CN";

/** localStorage 中保存界面语言选择的键名。 */
export const LOCALE_STORAGE_KEY = "clientflow.locale";

/** 在模块加载初期确定根节点的语言 class 名，供防闪烁脚本与 Provider 共用。 */
export const LOCALE_BOOT_CLASS = "i18n-loading";

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

/** 读取持久化的语言选择；无法访问 localStorage 时返回 null。 */
export function readStoredLocale(): Locale | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const stored = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    return isLocale(stored) ? stored : null;
  } catch {
    return null;
  }
}

/** 写入语言选择；隐私模式等导致写入失败时静默忽略。 */
export function persistLocale(locale: Locale): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
  } catch {
    // 存储不可用时仅保留本次会话内的选择
  }
}
