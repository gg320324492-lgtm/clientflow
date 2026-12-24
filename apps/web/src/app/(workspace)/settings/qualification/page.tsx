"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { QualificationSettings } from "./qualification-settings";



/**
 * 资格规则（CF-165，S10c 读取侧）。
 *
 * 只读展示代码中注册的资格路由策略版本、字段阈值与结果路由，用于解释自动
 * 路由结果。策略不在数据库里，修改需要新版本与部署；写接口留给后续卡。
 */
export default function QualificationSettingsPage() {
  const { t } = useI18n();
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">{t("settingsAdmin.app-workspace-settings-qualification-page.2")}</p>
        <h1>{t("settingsAdmin.app-workspace-settings-qualification-page.3")}</h1>
        <p className="page-summary">
          {t("settingsAdmin.app-workspace-settings-qualification-page.4")}</p>
        <p>
          <Link href="/settings">{t("settingsAdmin.app-workspace-settings-qualification-page.5")}</Link>
        </p>
      </header>

      <QualificationSettings />
    </PageContainer>
  );
}
