import type { Metadata } from "next";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { LeadsInbox } from "./leads-inbox";

export const metadata: Metadata = { title: "线索收件箱" };

/**
 * 线索收件箱（CF-072）。
 *
 * 筛选条件从 URL 查询串读取，因此页面在静态骨架外使用 Suspense 边界；
 * 数据请求全部在客户端完成，租户由服务端会话派生。
 */
export default function LeadsPage() {
  return (
    <PageContainer width="wide" className="page-leads">
      <header className="page-header">
        <p className="eyebrow">运营</p>
        <h1>线索收件箱</h1>
        <p className="page-summary">
          检索、筛选并浏览当前工作区的线索；点击任意一行进入线索详情。
        </p>
      </header>

      <Suspense fallback={<LoadingState label="正在加载线索…" />}>
        <LeadsInbox />
      </Suspense>
    </PageContainer>
  );
}
