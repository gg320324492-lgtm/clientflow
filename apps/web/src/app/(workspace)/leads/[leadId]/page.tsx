import type { Metadata } from "next";

import { PlannedPage } from "@/components/planned-page";

export const metadata: Metadata = { title: "线索详情" };

interface LeadDetailPageProps {
  params: Promise<{ leadId: string }>;
}

/** 线索详情从收件箱进入，不设顶级导航入口（CF-073 实现数据展示）。 */
export default async function LeadDetailPage({ params }: LeadDetailPageProps) {
  const { leadId } = await params;

  return (
    <PlannedPage
      title="线索详情"
      summary={`线索 ${leadId} 的概览、资格判断依据、CRM 状态与活动时间线。`}
      plannedBy="CF-073"
    />
  );
}
