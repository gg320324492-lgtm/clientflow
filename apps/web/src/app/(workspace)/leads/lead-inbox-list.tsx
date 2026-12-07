import type { LeadInboxItem } from "@clientflow/api-client";
import Link from "next/link";

import {
  formatLeadCreatedAt,
  lifecycleLabel,
  qualificationLabel,
} from "@/lib/leads-inbox";
import { leadDetailHref } from "@/lib/navigation";

const COLUMNS = ["联系人", "来源", "资格状态", "生命周期状态", "创建时间"] as const;

/** 一行线索；整行是到详情页的链接，点击行内任意位置都能进入。 */
export function LeadInboxRow({ lead }: { lead: LeadInboxItem }) {
  return (
    <Link className="lead-row" href={leadDetailHref(lead.id)}>
      <span className="lead-cell lead-cell-contact" data-label="联系人">
        <strong className="lead-contact-name">{lead.contact.display_name}</strong>
        {lead.contact.company ? <span className="lead-company">{lead.contact.company}</span> : null}
        {lead.message_summary ? <span className="lead-summary">{lead.message_summary}</span> : null}
      </span>

      <span className="lead-cell" data-label="来源">
        <span className="lead-source">{lead.source}</span>
        {lead.source_external_id ? (
          <span className="lead-subtle">#{lead.source_external_id}</span>
        ) : null}
      </span>

      <span className="lead-cell" data-label="资格状态">
        <span
          className={`badge badge-qualification badge-qualification-${lead.qualification_state}`}
        >
          {qualificationLabel(lead.qualification_state)}
        </span>
      </span>

      <span className="lead-cell" data-label="生命周期状态">
        {/* 生命周期是独立维度：用中性徽标，避免与资格状态的颜色语义混淆。 */}
        <span className="badge badge-lifecycle">{lifecycleLabel(lead.lifecycle_state)}</span>
      </span>

      <span className="lead-cell lead-created" data-label="创建时间">
        {formatLeadCreatedAt(lead.created_at)}
      </span>
    </Link>
  );
}

export interface LeadInboxListProps {
  leads: readonly LeadInboxItem[];
}

/** 线索列表；顺序完全来自服务端响应，前端不重排。 */
export function LeadInboxList({ leads }: LeadInboxListProps) {
  return (
    <div className="lead-list-wrap">
      <div className="lead-list-head" aria-hidden="true">
        {COLUMNS.map((column) => (
          <span key={column}>{column}</span>
        ))}
      </div>
      <ul className="lead-list" aria-label="线索列表">
        {leads.map((lead) => (
          <li key={lead.id}>
            <LeadInboxRow lead={lead} />
          </li>
        ))}
      </ul>
    </div>
  );
}