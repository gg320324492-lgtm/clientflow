import type { ReactNode } from "react";

import { EmptyState } from "@/components/async-state";

export interface PlannedPageProps {
  title: string;
  summary: string;
  /** 负责该页面数据展示的后续任务卡。 */
  plannedBy: string;
  detail?: ReactNode;
}

/**
 * 路由骨架页。
 *
 * CF-070 只交付应用骨架，不展示任何业务数据。这里明确告知用户页面尚未实现，
 * 并指出后续任务卡，避免让人误以为功能已经可用。
 */
export function PlannedPage({ title, summary, plannedBy, detail }: PlannedPageProps) {
  return (
    <section className="page">
      <header className="page-header">
        <p className="eyebrow">页面骨架</p>
        <h1>{title}</h1>
        <p className="page-summary">{summary}</p>
      </header>
      <EmptyState
        title="数据展示尚未实现"
        description={`应用骨架与导航已就绪；该页面的数据与交互由后续任务卡 ${plannedBy} 实现。`}
        action={detail}
      />
    </section>
  );
}
