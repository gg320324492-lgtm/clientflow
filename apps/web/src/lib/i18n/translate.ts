import { DEFAULT_LOCALE, type Locale } from "@/lib/i18n/locales";
import { enUSMessages } from "@/lib/i18n/messages/en-US";
import { zhCNMessages } from "@/lib/i18n/messages/zh-CN";

export type TranslationParams = Record<string, string | number>;

const MESSAGES: Record<Locale, Record<string, string>> = {
  "zh-CN": zhCNMessages,
  "en-US": enUSMessages,
};

/**
 * 当前生效的语言。模块级纯函数（标签映射、错误转换）通过 ``tr`` 读取它；
 * React 组件优先使用 ``useI18n()`` 返回的绑定函数，以便订阅语言变化。
 */
let activeLocale: Locale = DEFAULT_LOCALE;

export function setActiveLocale(locale: Locale): void {
  activeLocale = locale;
}

export function getActiveLocale(): Locale {
  return activeLocale;
}

/** 把 ``{name}`` 占位符替换为参数值；缺失参数时保留原占位符。 */
export function interpolate(template: string, params?: TranslationParams): string {
  if (!params) {
    return template;
  }
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

/** 按指定语言取文案；任一语言缺 key 时回退到中文，再回退到 key 本身。 */
export function translate(
  locale: Locale,
  key: string,
  params?: TranslationParams,
): string {
  const template = MESSAGES[locale][key] ?? zhCNMessages[key] ?? key;
  return interpolate(template, params);
}

/** 使用当前生效语言翻译，供非 React 模块中的纯函数调用。 */
export function tr(key: string, params?: TranslationParams): string {
  return translate(activeLocale, key, params);
}

/** 按语言格式化数字；集中封装便于组件与纯函数共用。 */
export function formatNumber(
  value: number,
  locale: Locale = activeLocale,
  options?: Intl.NumberFormatOptions,
): string {
  return new Intl.NumberFormat(locale, options).format(value);
}

/** 按语言格式化日期时间；默认带年份、月日与时分。 */
export function formatDateTime(
  value: Date | string | number,
  locale: Locale = activeLocale,
  options?: Intl.DateTimeFormatOptions,
): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) {
    return typeof value === "string" ? value : "";
  }
  return new Intl.DateTimeFormat(
    locale,
    options ?? {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    },
  ).format(date);
}

/** 按语言格式化日期（不含时间）。 */
export function formatDate(
  value: Date | string | number,
  locale: Locale = activeLocale,
  options?: Intl.DateTimeFormatOptions,
): string {
  return formatDateTime(value, locale, options ?? { year: "numeric", month: "2-digit", day: "2-digit" });
}
