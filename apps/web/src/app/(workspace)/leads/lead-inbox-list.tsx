"use client";
import { useI18n } from "@/components/i18n-provider";

import type { LeadInboxItem } from "@clientflow/api-client";
import Link from "next/link";

import {
  formatLeadCreatedAt,
  lifecycleLabel,
  qualificationLabel,
} from "@/lib/leads-inbox";
import { leadDetailHref } from "@/lib/navigation";

/** 表头列（CF-211）：在组件内按当前语言生成，语言切换后立即更新。 */
function inboxColumns(t: (key: string) => string): readonly string[] {
  return [
    t("leads.app-workspace-leads-lead-inbox-list.1"),
    t("leads.app-workspace-leads-lead-inbox-list.2"),
    t("leads.app-workspace-leads-lead-inbox-list.3"),
    t("leads.app-workspace-leads-lead-inbox-list.4"),
    t("leads.app-workspace-leads-lead-inbox-list.5"),
  ];
}

/** 一行线索；内容区域整体是到详情页的链接，复选框独立于链接。 */
export function LeadInboxRow({
  lead,
  selected,
  onToggle,
}: {
  lead: LeadInboxItem;
  selected?: boolean;
  onToggle?: (leadId: string) => void;
}) {
  const { t } = useI18n();
  return (
    <li className="lead-row">
      {onToggle ? (
        <span className="lead-select-cell">
          <input
            type="checkbox"
            aria-label={t("leads.app-workspace-leads-lead-inbox-list.6", { v0: lead.contact.display_name })}
            checked={selected ?? false}
            onChange={() => onToggle(lead.id)}
          />
        </span>
      ) : null}
      <Link className="lead-row-link" href={leadDetailHref(lead.id)}>
        <span className="lead-cell lead-cell-contact" data-label={t("leads.app-workspace-leads-lead-inbox-list.7")}>
          <strong className="lead-contact-name">{lead.contact.display_name}</strong>
          {lead.contact.company ? <span className="lead-company">{lead.contact.company}</span> : null}
          {lead.message_summary ? <span className="lead-summary">{lead.message_summary}</span> : null}
        </span>

        <span className="lead-cell" data-label={t("leads.app-workspace-leads-lead-inbox-list.8")}>
          <span className="lead-source">{lead.source}</span>
          {lead.source_external_id ? (
            <span className="lead-subtle">#{lead.source_external_id}</span>
          ) : null}
        </span>

        <span className="lead-cell" data-label={t("leads.app-workspace-leads-lead-inbox-list.9")}>
          <span
            className={`badge badge-qualification badge-qualification-${lead.qualification_state}`}
          >
            {qualificationLabel(lead.qualification_state)}
          </span>
        </span>

        <span className="lead-cell" data-label={t("leads.app-workspace-leads-lead-inbox-list.10")}>
          {/* 生命周期是独立维度：用中性徽标，避免与资格状态的颜色语义混淆。 */}
          <span className="badge badge-lifecycle">{lifecycleLabel(lead.lifecycle_state)}</span>
        </span>

        <span className="lead-cell lead-created" data-label={t("leads.app-workspace-leads-lead-inbox-list.11")}>
          {formatLeadCreatedAt(lead.created_at)}
        </span>
      </Link>
    </li>
  );
}

export interface LeadInboxSelection {
  selectedIds: ReadonlySet<string>;
  onToggle: (leadId: string) => void;
  onToggleAll: (checked: boolean) => void;
}

export interface LeadInboxListProps {
  leads: readonly LeadInboxItem[];
  /** 提供选择回调时渲染复选框列；缺省时保持只读列表。 */
  selection?: LeadInboxSelection;
}

/** 线索列表；顺序完全来自服务端响应，前端不重排。 */
export function LeadInboxList({ leads, selection }: LeadInboxListProps) {
  const { t } = useI18n();
  const allSelected =
    leads.length > 0 && leads.every((lead) => selection?.selectedIds.has(lead.id) ?? false);
  const someSelected = leads.some((lead) => selection?.selectedIds.has(lead.id) ?? false);
  const columns = inboxColumns(t);

  return (
    <div className="lead-list-wrap">
      <div className="lead-list-head">
        {selection ? (
          <span className="lead-select-cell">
            <input
              type="checkbox"
              aria-label={t("leads.app-workspace-leads-lead-inbox-list.12")}
              checked={allSelected}
              ref={(input) => {
                if (input) {
                  input.indeterminate = someSelected && !allSelected;
                }
              }}
              onChange={(event) => selection.onToggleAll(event.target.checked)}
            />
          </span>
        ) : null}
        {columns.map((column) => (
          <span key={column}>{column}</span>
        ))}
      </div>
      <ul className="lead-list" aria-label={t("leads.app-workspace-leads-lead-inbox-list.13")}>
        {leads.map((lead) => (
          <LeadInboxRow
            key={lead.id}
            lead={lead}
            selected={selection?.selectedIds.has(lead.id) ?? false}
            onToggle={selection?.onToggle}
          />
        ))}
      </ul>
    </div>
  );
}