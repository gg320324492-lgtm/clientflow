"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { ReviewQueue } from "./review-queue";



/**
 * 复核队列（CF-074）。
 *
 * 筛选与分页从 URL 查询串读取，因此静态骨架外使用 Suspense 边界；
 * 所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function ReviewsPage() {
  const { t } = useI18n();
  return (
    <PageContainer width="wide" className="page-reviews">
      <header className="page-header">
        <p className="eyebrow">{t("reviews.app-workspace-reviews-page.2")}</p>
        <h1>{t("reviews.app-workspace-reviews-page.3")}</h1>
        <p className="page-summary">
          {t("reviews.app-workspace-reviews-page.4")}</p>
      </header>

      <Suspense fallback={<LoadingState label={t("reviews.app-workspace-reviews-page.5")} />}>
        <ReviewQueue />
      </Suspense>
    </PageContainer>
  );
}
