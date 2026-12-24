"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { ActivityFeed } from "./activity-feed";



/**
 * 活动记录（CF-076）。
 *
 * 筛选与游标来自 URL 查询串，因此静态骨架外使用 Suspense 边界；
 * 所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function ActivityPage() {
  const { t } = useI18n();
  return (
    <PageContainer width="wide" className="page-activity">
      <header className="page-header">
        <p className="eyebrow">{t("activity.app-workspace-activity-page.2")}</p>
        <h1>{t("activity.app-workspace-activity-page.3")}</h1>
        <p className="page-summary">
          {t("activity.app-workspace-activity-page.4")}</p>
      </header>

      <Suspense fallback={<LoadingState label={t("activity.app-workspace-activity-page.5")} />}>
        <ActivityFeed />
      </Suspense>
    </PageContainer>
  );
}
