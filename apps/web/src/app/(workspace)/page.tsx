import type { Metadata } from "next";

import { PageContainer } from "@/components/page-container";

import { OverviewDashboard } from "./overview-dashboard";

export const metadata: Metadata = { title: "总览" };

/**
 * 总览（CF-071）。
 *
 * 数据全部在客户端请求 `GET /api/v1/overview/summary`；租户由服务端会话
 * 派生，页面不读取也不传递 `tenant_id`。
 */
export default function OverviewPage() {
  return (
    <PageContainer className="page-overview">
      <header className="page-header">
        <p className="eyebrow">运营</p>
        <h1>总览</h1>
        <p className="page-summary">
          事件驱动的运营指标、数据新鲜度与需要关注的事项。
        </p>
      </header>

      <OverviewDashboard />
    </PageContainer>
  );
}
