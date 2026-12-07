import type { Metadata } from "next";

import { PlannedPage } from "@/components/planned-page";

export const metadata: Metadata = { title: "复核队列" };

export default function ReviewsPage() {
  return (
    <PlannedPage
      title="复核队列"
      summary="查看需要人工判断的线索，并记录复核结论。"
      plannedBy="CF-074"
    />
  );
}
