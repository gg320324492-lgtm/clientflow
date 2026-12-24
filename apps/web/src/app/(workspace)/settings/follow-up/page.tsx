"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { FollowUpSettings } from "./follow-up-settings";



/**
 * 跟进策略（CF-162，S10d 第一步）。
 *
 * 只读展示当前生效的通信策略版本与司法管辖区规则；创建/修改版本留给后续卡。
 * 租户由服务端会话派生，页面从不传递 ``tenant_id``。
 */
export default function FollowUpPolicyPage() {
  const { t } = useI18n();
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">{t("settingsAdmin.app-workspace-settings-follow-up-page.2")}</p>
        <h1>{t("settingsAdmin.app-workspace-settings-follow-up-page.3")}</h1>
        <p className="page-summary">
          {t("settingsAdmin.app-workspace-settings-follow-up-page.4")}</p>
        <p>
          <Link href="/settings">{t("settingsAdmin.app-workspace-settings-follow-up-page.5")}</Link>
        </p>
      </header>

      <FollowUpSettings />
    </PageContainer>
  );
}
