"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { TeamSettings } from "./team-settings";



/**
 * 团队与角色（CF-158，S10b）。
 *
 * 查看当前工作区成员并调整角色/状态；邀请与所有权转移不在本页范围内。
 * 租户由服务端会话派生，页面从不传递 ``tenant_id``。
 */
export default function TeamPage() {
  const { t } = useI18n();
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">{t("settingsAdmin.app-workspace-settings-team-page.2")}</p>
        <h1>{t("settingsAdmin.app-workspace-settings-team-page.3")}</h1>
        <p className="page-summary">
          {t("settingsAdmin.app-workspace-settings-team-page.4")}</p>
        <p>
          <Link href="/settings">{t("settingsAdmin.app-workspace-settings-team-page.5")}</Link>
        </p>
      </header>

      <TeamSettings />
    </PageContainer>
  );
}
