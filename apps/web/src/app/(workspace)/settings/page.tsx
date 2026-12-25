"use client";
import { useI18n } from "@/components/i18n-provider";

import { Suspense } from "react";

import { PageContainer } from "@/components/page-container";

import { SettingsTabs } from "./settings-tabs";

function SettingsTabsFallback() {
  const { t } = useI18n();
  return <p className="settings-tab-description">{t("common.loading")}</p>;
}

/**
 * 集成与设置（CF-077 / CF-202）。
 *
 * 通过标签页组织集成连接、团队与角色、跟进策略、资格规则与工作区设置；
 * 当前标签与 `?tab=` 同步。所有数据请求在客户端完成，租户由服务端会话派生；
 * 凭据保存后永不显示。
 */
export default function SettingsPage() {
  const { t } = useI18n();
  return (
    <PageContainer width="wide" className="page-settings">
      <header className="page-header">
        <p className="eyebrow">{t("settings.app-workspace-settings-page.2")}</p>
        <h1>{t("settings.app-workspace-settings-page.3")}</h1>
        <p className="page-summary">{t("settings.app-workspace-settings-page.15")}</p>
      </header>

      <Suspense fallback={<SettingsTabsFallback />}>
        <SettingsTabs />
      </Suspense>
    </PageContainer>
  );
}
