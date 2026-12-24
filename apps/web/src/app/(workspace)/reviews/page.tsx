import type { Metadata } from "next";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { ReviewQueue } from "./review-queue";

export const metadata: Metadata = { title: "复核队列" };

/**
 * 复核队列（CF-074）。
 *
 * 筛选与分页从 URL 查询串读取，因此静态骨架外使用 Suspense 边界；
 * 所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function ReviewsPage() {
  return (
    <PageContainer className="page-reviews">
      <header className="page-header">
        <p className="eyebrow">运营</p>
        <h1>复核队列</h1>
        <p className="page-summary">
          查看需要人工判断的线索、判定理由与命中规则，并记录复核结论。
        </p>
      </header>

      <Suspense fallback={<LoadingState label="正在加载复核队列…" />}>
        <ReviewQueue />
      </Suspense>
    </PageContainer>
  );
}
