"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { IntegrationsSettings } from "./integrations-settings";



/**
 * 集成与设置（CF-077）。
 *
 * CRM 连接、邮件连接与发件人、CRM 字段映射三块。所有数据请求在客户端完成，
 * 租户由服务端会话派生；凭据保存后永不显示。
 */
export default function SettingsPage() {
  const { t } = useI18n();
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">{t("settings.app-workspace-settings-page.2")}</p>
        <h1>{t("settings.app-workspace-settings-page.3")}</h1>
        <p className="page-summary">
          {t("settings.app-workspace-settings-page.4")}</p>
      </header>

      <nav className="settings-links" aria-label={t("settings.app-workspace-settings-page.5")}>
        <Link href="/settings/team" className="settings-link-card">
          <strong>{t("settings.app-workspace-settings-page.6")}</strong>
          <span>{t("settings.app-workspace-settings-page.7")}</span>
        </Link>
        <Link href="/settings/follow-up" className="settings-link-card">
          <strong>{t("settings.app-workspace-settings-page.8")}</strong>
          <span>{t("settings.app-workspace-settings-page.9")}</span>
        </Link>
        <Link href="/settings/qualification" className="settings-link-card">
          <strong>{t("settings.app-workspace-settings-page.10")}</strong>
          <span>{t("settings.app-workspace-settings-page.11")}</span>
        </Link>
        <Link href="/settings/workspace" className="settings-link-card">
          <strong>{t("settings.app-workspace-settings-page.12")}</strong>
          <span>{t("settings.app-workspace-settings-page.13")}</span>
        </Link>
      </nav>

      <IntegrationsSettings />
    </PageContainer>
  );
}
