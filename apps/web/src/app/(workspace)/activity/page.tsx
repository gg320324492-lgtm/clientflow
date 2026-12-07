import type { Metadata } from "next";
import Link from "next/link";

import { PlannedPage } from "@/components/planned-page";

export const metadata: Metadata = { title: "活动记录" };

export default function ActivityPage() {
  return (
    <PlannedPage
      title="活动记录"
      summary="运行历史、步骤时间线、错误与重试预览。"
      plannedBy="CF-076"
      detail={<Link href="/activity/runs/demo-run">查看运行详情路由示例</Link>}
    />
  );
}
