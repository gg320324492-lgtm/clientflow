"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";
import { use } from "react";

import { PageContainer } from "@/components/page-container";

import { LeadDetailView } from "./lead-detail-view";



interface LeadDetailPageProps {
  params: Promise<{ leadId: string }>;
}

/**
 * 线索详情（CF-073）。
 *
 * 线索 ID 来自路由参数；数据请求在客户端完成，租户由服务端会话派生。
 * 详情从收件箱进入，不设顶级导航入口。
 */
export default function LeadDetailPage({ params }: LeadDetailPageProps) {
  const { t } = useI18n();
  const { leadId } = use(params);

  return (
    <PageContainer width="default" className="page-lead-detail">
      <Link className="back-link" href="/leads">
        {t("leads.app-workspace-leads-leadid-page.2")}</Link>

      <header className="page-header">
        <p className="eyebrow">{t("leads.app-workspace-leads-leadid-page.3")}</p>
        <h1>{t("leads.app-workspace-leads-leadid-page.4")}</h1>
        <p className="page-summary">
          {t("leads.app-workspace-leads-leadid-page.5")}</p>
      </header>

      <LeadDetailView leadId={leadId} />
    </PageContainer>
  );
}
