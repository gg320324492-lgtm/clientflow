"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";
import { Suspense, use } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { RunDetailView } from "./run-detail-view";



interface RunDetailPageProps {
  params: Promise<{ runId: string }>;
}

/**
 * 运行详情（CF-076）。
 *
 * 展示运行本体、步骤与每次尝试、外部操作状态及有序时间线，并提供只读的
 * 重试资格预览。页面没有任何写入型操作入口。
 */
export default function RunDetailPage({ params }: RunDetailPageProps) {
  const { t } = useI18n();
  const { runId } = use(params);

  return (
    <PageContainer width="wide" className="page-run-detail">
      <header className="page-header">
        <p className="eyebrow">
          <Link href="/activity">{t("activity.app-workspace-activity-runs-runid-page.2")}</Link> {t("activity.app-workspace-activity-runs-runid-page.3")}</p>
        <h1>{t("activity.app-workspace-activity-runs-runid-page.4")}</h1>
        <p className="page-summary">
          {t("activity.app-workspace-activity-runs-runid-page.5")}{" "}<code className="run-detail-id">{runId}</code> {t("activity.app-workspace-activity-runs-runid-page.6")}</p>
      </header>

      <Suspense fallback={<LoadingState label={t("activity.app-workspace-activity-runs-runid-page.7")} />}>
        <RunDetailView runId={runId} />
      </Suspense>
    </PageContainer>
  );
}
