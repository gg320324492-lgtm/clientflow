"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";


import { PageContainer } from "@/components/page-container";

import { OverviewDashboard } from "./overview-dashboard";



/**
 * 总览（CF-071）。
 *
 * 数据全部在客户端请求 `GET /api/v1/overview/summary`；租户由服务端会话
 * 派生，页面不读取也不传递 `tenant_id`。
 */
export default function OverviewPage() {
  const { t } = useI18n();
  return (
    <PageContainer width="xl" className="page-overview">
      <header className="page-header">
        <p className="eyebrow">{t("overview.app-workspace-page.2")}</p>
        <h1>{t("overview.app-workspace-page.3")}</h1>
        <p className="page-summary">
          {t("overview.app-workspace-page.4")}</p>
      </header>

      <OverviewDashboard />
    </PageContainer>
  );
}
