"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import {
  DEFAULT_LOCALE,
  LOCALE_BOOT_CLASS,
  persistLocale,
  readStoredLocale,
  type Locale,
} from "@/lib/i18n/locales";
import {
  formatDate as formatDateForLocale,
  formatDateTime as formatDateTimeForLocale,
  formatNumber as formatNumberForLocale,
  setActiveLocale,
  translate,
  type TranslationParams,
} from "@/lib/i18n/translate";

export type TranslateFn = (key: string, params?: TranslationParams) => string;

export interface I18nContextValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  t: TranslateFn;
  formatNumber: (value: number, options?: Intl.NumberFormatOptions) => string;
  formatDateTime: (value: Date | string | number, options?: Intl.DateTimeFormatOptions) => string;
  formatDate: (value: Date | string | number, options?: Intl.DateTimeFormatOptions) => string;
}

function createValue(locale: Locale, setLocale: (locale: Locale) => void): I18nContextValue {
  return {
    locale,
    setLocale,
    t: (key, params) => translate(locale, key, params),
    formatNumber: (value, options) => formatNumberForLocale(value, locale, options),
    formatDateTime: (value, options) => formatDateTimeForLocale(value, locale, options),
    formatDate: (value, options) => formatDateForLocale(value, locale, options),
  };
}

const noopSetLocale = () => undefined;

const I18nContext = createContext<I18nContextValue>(
  createValue(DEFAULT_LOCALE, noopSetLocale),
);

// ---- 语言外部存储：组件通过 useSyncExternalStore 订阅，切换时无需 effect 内 setState ----
let clientLocale: Locale | null = null;
const listeners = new Set<() => void>();

function getClientLocale(): Locale {
  if (clientLocale === null) {
    clientLocale = readStoredLocale() ?? DEFAULT_LOCALE;
    setActiveLocale(clientLocale);
  } else {
    setActiveLocale(clientLocale);
  }
  return clientLocale;
}

function getServerLocale(): Locale {
  return DEFAULT_LOCALE;
}

function subscribeLocale(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function changeLocale(next: Locale): void {
  clientLocale = next;
  setActiveLocale(next);
  persistLocale(next);
  for (const listener of listeners) {
    listener();
  }
}

export interface I18nProviderProps {
  children: ReactNode;
}

/**
 * 全局语言状态。
 *
 * 首屏由服务端按默认语言渲染；根布局里的内联防闪烁脚本在持久化为英文时
 * 先隐藏页面，水合完成后 Provider 切换到存储语言再移除隐藏类，避免中英文闪烁。
 */
export function I18nProvider({ children }: I18nProviderProps) {
  const locale = useSyncExternalStore(subscribeLocale, getClientLocale, getServerLocale);

  useLayoutEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.setAttribute("data-locale", locale);
  }, [locale]);

  // 等水合与存储语言同步完成后再显示页面，避免中文一闪而过
  useEffect(() => {
    document.documentElement.classList.remove(LOCALE_BOOT_CLASS);
  }, [locale]);

  // 测试或热更新卸载后清理模块级状态，避免污染下一次挂载
  useEffect(
    () => () => {
      clientLocale = null;
      setActiveLocale(DEFAULT_LOCALE);
    },
    [],
  );

  const setLocale = useCallback((next: Locale) => {
    changeLocale(next);
  }, []);

  const value = useMemo(() => createValue(locale, setLocale), [locale, setLocale]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/** 读取当前语言与翻译函数；在 Provider 外使用时回退到默认中文。 */
export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
