import type { Metadata } from "next";
import type { ReactNode } from "react";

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
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
