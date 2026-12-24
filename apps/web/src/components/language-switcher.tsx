"use client";

import { useI18n } from "@/components/i18n-provider";
import { LOCALES, type Locale } from "@/lib/i18n/locales";

const LANGUAGE_LABEL_KEYS: Record<Locale, string> = {
  "zh-CN": "common.language.zh",
  "en-US": "common.language.en",
};

/** 顶栏语言切换：中文 / English，选择立即生效并写入 localStorage。 */
export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();

  return (
    <div
      className="locale-switcher"
      role="group"
      aria-label={t("common.languageSwitcher")}
    >
      {LOCALES.map((option) => {
        const active = option === locale;
        return (
          <button
            key={option}
            type="button"
            className={`locale-switcher-button${active ? " is-active" : ""}`}
            aria-pressed={active}
            lang={option}
            onClick={() => {
              if (!active) {
                setLocale(option);
              }
            }}
          >
            {t(LANGUAGE_LABEL_KEYS[option])}
          </button>
        );
      })}
    </div>
  );
}
