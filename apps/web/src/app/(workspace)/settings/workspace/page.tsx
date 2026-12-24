"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { WorkspaceSettingsContainer } from "./workspace-settings-container";



/**
 * 工作区设置（CF-163，S10a）。
 *
 * 查看工作区名称、slug、时区、语言区域与状态；Owner 可修改名称与时区。
 * 租户由服务端会话派生，页面从不传递 ``tenant_id``。
 */
export default function WorkspaceSettingsPage() {
  const { t } = useI18n();
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">{t("settingsAdmin.app-workspace-settings-workspace-page.2")}</p>
        <h1>{t("settingsAdmin.app-workspace-settings-workspace-page.3")}</h1>
        <p className="page-summary">
          {t("settingsAdmin.app-workspace-settings-workspace-page.4")}</p>
        <p>
          <Link href="/settings">{t("settingsAdmin.app-workspace-settings-workspace-page.5")}</Link>
        </p>
      </header>

      <WorkspaceSettingsContainer />
    </PageContainer>
  );
}
