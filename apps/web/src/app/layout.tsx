import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ThemeProvider } from "@/components/theme-provider";
import { THEME_INIT_SCRIPT } from "@/lib/theme/theme";
import { I18nProvider } from "@/components/i18n-provider";
import { LocaleDocumentSync } from "@/components/locale-document-sync";
import { LOCALE_BOOT_CLASS, LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "ClientFlow",
    template: "%s · ClientFlow",
  },
  description: "ClientFlow operations workspace: lead inbox, review queue and run activity.",
};

/**
 * 首屏防闪烁脚本：若已持久化英文，则在 React 水合前先标记根节点并隐藏页面，
 * 由 I18nProvider 切换到英文后的 layout effect 再恢复显示。
 */
const localeBootScript = `(function(){try{var l=window.localStorage.getItem(${JSON.stringify(
  LOCALE_STORAGE_KEY,
)});if(l){document.documentElement.lang=l;document.documentElement.setAttribute("data-locale",l);if(l!=="zh-CN"){document.documentElement.classList.add(${JSON.stringify(
  LOCALE_BOOT_CLASS,
)});}}}catch(e){}})();`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // 首屏内联脚本会在水合前写入 data-theme/dark class 与 locale class，故忽略 html 属性差异。
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
        <script dangerouslySetInnerHTML={{ __html: localeBootScript }} />
      </head>
      <body>
        <ThemeProvider>
          <I18nProvider>
            <LocaleDocumentSync />
            {children}
          </I18nProvider>
        </ThemeProvider>      </body>
    </html>
  );
}
