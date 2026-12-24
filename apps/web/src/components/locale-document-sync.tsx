"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { useI18n } from "@/components/i18n-provider";

/** 根据当前路由与语言同步浏览器标签页标题。 */
export function LocaleDocumentSync() {
  const pathname = usePathname();
  const { locale, t } = useI18n();

  useEffect(() => {
    const key = titleKeyForPath(pathname ?? "/");
    document.title = `${t(key)} · ClientFlow`;
  }, [pathname, locale, t]);

  return null;
}

function titleKeyForPath(pathname: string): string {
  if (pathname === "/login") return "titles.login";
  if (pathname === "/") return "titles.overview";
  if (pathname === "/leads") return "titles.leads";
  if (pathname.startsWith("/leads/")) return "titles.leadDetail";
  if (pathname === "/reviews") return "titles.reviews";
  if (pathname === "/activity") return "titles.activity";
  if (pathname.startsWith("/activity/runs/")) return "titles.runDetail";
  if (pathname === "/automations") return "titles.automations";
  if (pathname.startsWith("/automations/") && pathname.endsWith("/editor")) return "titles.editor";
  if (pathname === "/settings") return "titles.settings";
  if (pathname === "/settings/team") return "titles.team";
  if (pathname === "/settings/follow-up") return "titles.followUp";
  if (pathname === "/settings/qualification") return "titles.qualification";
  if (pathname === "/settings/workspace") return "titles.workspace";
  return "titles.overview";
}
