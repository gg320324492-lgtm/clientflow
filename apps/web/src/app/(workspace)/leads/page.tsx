"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { LeadsInbox } from "./leads-inbox";



/**
 * 线索收件箱（CF-072）。
 *
 * 筛选条件从 URL 查询串读取，因此页面在静态骨架外使用 Suspense 边界；
 * 数据请求全部在客户端完成，租户由服务端会话派生。
 */
export default function LeadsPage() {
  const { t } = useI18n();
  return (
    <PageContainer width="wide" className="page-leads">
      <header className="page-header">
        <p className="eyebrow">{t("leads.app-workspace-leads-page.2")}</p>
        <h1>{t("leads.app-workspace-leads-page.3")}</h1>
        <p className="page-summary">
          {t("leads.app-workspace-leads-page.4")}</p>
      </header>

      <Suspense fallback={<LoadingState label={t("leads.app-workspace-leads-page.5")} />}>
        <LeadsInbox />
      </Suspense>
    </PageContainer>
  );
}
