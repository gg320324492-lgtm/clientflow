import type { Metadata } from "next";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { ActivityFeed } from "./activity-feed";

export const metadata: Metadata = { title: "活动记录" };

/**
 * 活动记录（CF-076）。
 *
 * 筛选与游标来自 URL 查询串，因此静态骨架外使用 Suspense 边界；
 * 所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function ActivityPage() {
  return (
    <PageContainer width="wide" className="page-activity">
      <header className="page-header">
        <p className="eyebrow">可观测性</p>
        <h1>活动记录</h1>
        <p className="page-summary">
          查看运行历史、失败原因与重试资格预览。本页只读，不执行重试、取消或对账。
        </p>
      </header>

      <Suspense fallback={<LoadingState label="正在加载运行记录…" />}>
        <ActivityFeed />
      </Suspense>
    </PageContainer>
  );
}
