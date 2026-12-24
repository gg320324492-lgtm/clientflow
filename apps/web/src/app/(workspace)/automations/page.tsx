"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";


import { PageContainer } from "@/components/page-container";

import { AutomationsStatus } from "./automations-status";



/**
 * 自动化状态（CF-075）。
 *
 * 展示预置自动化、状态、最近一次运行与安全设置。自动化暂停与紧急出站暂停是
 * 两个彼此独立的控件，分别在「预置自动化」与「紧急出站暂停」两个区块里。
 * 所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function AutomationsPage() {
  const { t } = useI18n();
  return (
    <PageContainer width="wide" className="page-automations">
      <header className="page-header">
        <p className="eyebrow">{t("automations.app-workspace-automations-page.2")}</p>
        <h1>{t("automations.app-workspace-automations-page.3")}</h1>
        <p className="page-summary">
          {t("automations.app-workspace-automations-page.4")}</p>
      </header>

      <AutomationsStatus />
    </PageContainer>
  );
}
