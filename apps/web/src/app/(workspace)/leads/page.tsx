import type { Metadata } from "next";
import Link from "next/link";

import { PlannedPage } from "@/components/planned-page";
import { leadDetailHref } from "@/lib/navigation";

export const metadata: Metadata = { title: "线索收件箱" };

export default function LeadsPage() {
  return (
    <PlannedPage
      title="线索收件箱"
      summary="检索、筛选、排序并按行进入线索详情。"
      plannedBy="CF-072"
      detail={
        <Link href={leadDetailHref("demo-lead")}>查看线索详情路由示例</Link>
      }
    />
  );
}
