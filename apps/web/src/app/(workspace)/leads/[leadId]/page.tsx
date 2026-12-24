import type { Metadata } from "next";
import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { LeadDetailView } from "./lead-detail-view";

export const metadata: Metadata = { title: "线索详情" };

interface LeadDetailPageProps {
  params: Promise<{ leadId: string }>;
}

/**
 * 线索详情（CF-073）。
 *
 * 线索 ID 来自路由参数；数据请求在客户端完成，租户由服务端会话派生。
 * 详情从收件箱进入，不设顶级导航入口。
 */
export default async function LeadDetailPage({ params }: LeadDetailPageProps) {
  const { leadId } = await params;

  return (
    <PageContainer width="wide" className="page-lead-detail">
      <Link className="back-link" href="/leads">
        ← 返回线索收件箱
      </Link>

      <header className="page-header">
        <p className="eyebrow">线索</p>
        <h1>线索详情</h1>
        <p className="page-summary">
          线索概览、资格判断依据、CRM 写入状态与活动时间线。
        </p>
      </header>

      <LeadDetailView leadId={leadId} />
    </PageContainer>
  );
}
