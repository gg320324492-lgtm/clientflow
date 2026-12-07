import type { Metadata } from "next";

import { PlannedPage } from "@/components/planned-page";

export const metadata: Metadata = { title: "运行详情" };

interface RunDetailPageProps {
  params: Promise<{ runId: string }>;
}

export default async function RunDetailPage({ params }: RunDetailPageProps) {
  const { runId } = await params;

  return (
    <PlannedPage
      title="运行详情"
      summary={`运行 ${runId} 的步骤时间线、尝试次数、错误与外部副作用状态。`}
      plannedBy="CF-076"
    />
  );
}
