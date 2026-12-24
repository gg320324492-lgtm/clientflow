import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ThemeProvider } from "@/components/theme-provider";
import { THEME_INIT_SCRIPT } from "@/lib/theme/theme";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "ClientFlow 运营工作台",
    template: "%s · ClientFlow",
  },
  description: "AI 辅助线索运营层：收件箱、复核队列与运行活动。",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // 首屏内联脚本会在水合前写入 data-theme 与 dark class，故忽略 html 属性差异。
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <ThemeProvider>{children}</ThemeProvider>
      </body>
    </html>
  );
}
