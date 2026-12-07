import type { Metadata } from "next";

import { PlannedPage } from "@/components/planned-page";

export const metadata: Metadata = { title: "总览" };

export default function OverviewPage() {
  return (
    <PlannedPage
      title="总览"
      summary="事件驱动的运营指标与需要关注的运行状态。"
      plannedBy="CF-071"
    />
  );
}
