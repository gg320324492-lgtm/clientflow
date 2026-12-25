"use client";

import { useI18n } from "@/components/i18n-provider";

/**
 * 路由级加载骨架（CF-210）。
 *
 * 与页面骨架使用同一套令牌与形状，在 App Router 切换路由时作为
 * loading.tsx 的轻量反馈；role="status" 让屏幕阅读器感知进展。
 */
export function RouteLoading() {
  const { t } = useI18n();
  return (
    <div className="page route-loading" role="status" aria-live="polite" aria-busy="true">
      <span className="sr-only">{t("common.loading")}</span>
      <span className="route-skeleton route-skeleton-title" aria-hidden="true" />
      <span className="route-skeleton route-skeleton-short" aria-hidden="true" />
      <span className="route-skeleton route-skeleton-card" aria-hidden="true" />
      <span className="route-skeleton route-skeleton-card" aria-hidden="true" />
    </div>
  );
}
