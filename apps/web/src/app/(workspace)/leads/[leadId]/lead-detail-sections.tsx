"use client";
import { useI18n } from "@/components/i18n-provider";

import type {
  LeadContact,
  LeadCrmWrite,
  LeadDetailLead,
  LeadExtraction,
  LeadReview,
  LeadRoutingDecision,
} from "@clientflow/api-client";
import type { ReactNode } from "react";

import {
  crmStateLabel,
  extractionFields,
  formatDetailTimestamp,
  presentRoutingReason,
  reviewOutcomeLabel,
  routingOutcomeLabel,
} from "@/lib/lead-detail";
import { lifecycleLabel, qualificationLabel } from "@/lib/leads-inbox";

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="detail-row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function NoneBlock({ label }: { label: string }) {
  const { t } = useI18n();
  return (
    <p className="detail-empty" data-testid={`empty-${label}`}>
      {t("leads.app-workspace-leads-leadid-lead-detail-sections.1")}</p>
  );
}

function DetailCard({
  title,
  source,
  children,
}: {
  title: string;
  source?: "auto" | "manual";
  children: ReactNode;
}) {
  const { t } = useI18n();
  return (
    <section className="detail-card" data-source={source}>
      <header className="detail-card-header">
        <h2>{title}</h2>
        {source === "auto" ? <span className="detail-source">{t("leads.app-workspace-leads-leadid-lead-detail-sections.2")}</span> : null}
        {source === "manual" ? <span className="detail-source">{t("leads.app-workspace-leads-leadid-lead-detail-sections.3")}</span> : null}
      </header>
      {children}
    </section>
  );
}

export interface LeadOverviewProps {
  lead: LeadDetailLead;
  contact: LeadContact;
}

/** 线索本体与联系人。资格状态与生命周期状态分列展示，不合并。 */
export function LeadOverview({ lead, contact }: LeadOverviewProps) {
  const { t } = useI18n();
  return (
    <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.4")}>
      <div className="detail-contact">
        <h3>{contact.display_name}</h3>
        <p className="detail-contact-company">{contact.company ?? t("leads.app-workspace-leads-leadid-lead-detail-sections.5")}</p>
      </div>

      <div className="detail-badges">
        <span
          className={`badge badge-qualification-${lead.qualification_state}`}
          title={t("leads.app-workspace-leads-leadid-lead-detail-sections.6")}
        >
          {t("leads.app-workspace-leads-leadid-lead-detail-sections.7")}{qualificationLabel(lead.qualification_state)}
        </span>
        <span className="badge badge-lifecycle" title={t("leads.app-workspace-leads-leadid-lead-detail-sections.8")}>
          {t("leads.app-workspace-leads-leadid-lead-detail-sections.9")}{lifecycleLabel(lead.lifecycle_state)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.10")}>
          <code>{lead.id}</code>
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.11")}>{lead.source}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.12")}>{lead.source_external_id ?? t("leads.app-workspace-leads-leadid-lead-detail-sections.13")}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.14")}>{lead.message_summary ?? t("leads.app-workspace-leads-leadid-lead-detail-sections.15")}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.16")}>{formatDetailTimestamp(lead.created_at)}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.17")}>{formatDetailTimestamp(lead.updated_at)}</DetailRow>
      </dl>
    </DetailCard>
  );
}

export interface LeadExtractionPanelProps {
  extraction: LeadExtraction | null;
}

/** 最新抽取结果：版本、模型、证据字段与摘要，全部来自服务端。 */
export function LeadExtractionPanel({ extraction }: LeadExtractionPanelProps) {
  const { t } = useI18n();
  if (!extraction) {
    return (
      <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.18")}>
        <NoneBlock label="extraction" />
      </DetailCard>
    );
  }

  const fields = extractionFields(extraction.extraction);

  return (
    <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.19")}>
      <div className="detail-badges">
        <span className="badge badge-version">{t("leads.app-workspace-leads-leadid-lead-detail-sections.20")}{extraction.version}</span>
        <span className="badge badge-lifecycle">{extraction.provider}</span>
        <span className="badge badge-lifecycle">{extraction.model_id}</span>
      </div>

      <dl className="detail-list">
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.21")}>{extraction.prompt_version}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.22")}>{extraction.schema_version}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.23")}>
          {extraction.summary_strategy_version}
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.24")}>
          {formatDetailTimestamp(extraction.created_at)}
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.25")}>{extraction.latency_ms} ms</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.26")}>
          {extraction.input_tokens === null && extraction.output_tokens === null
            ? t("leads.app-workspace-leads-leadid-lead-detail-sections.27")
            : t("leads.app-workspace-leads-leadid-lead-detail-sections.28", { v0: extraction.input_tokens ?? t("leads.tokenFallbackNone"), v1: extraction.output_tokens ?? t("leads.tokenFallbackNone") })}
        </DetailRow>
      </dl>

      <div className="detail-block">
        <h3>{t("leads.app-workspace-leads-leadid-lead-detail-sections.29")}</h3>
        <p className="detail-summary">{extraction.summary}</p>
      </div>

      <div className="detail-block">
        <h3>{t("leads.app-workspace-leads-leadid-lead-detail-sections.30")}</h3>
        {fields.length === 0 ? (
          <NoneBlock label="extraction-fields" />
        ) : (
          <dl className="detail-list detail-list-compact">
            {fields.map((field) => (
              <DetailRow key={field.key} label={field.key}>
                {field.value}
              </DetailRow>
            ))}
          </dl>
        )}
      </div>
    </DetailCard>
  );
}

export interface LeadRoutingPanelProps {
  routing: LeadRoutingDecision | null;
}

/** 自动路由判定。``data-source="auto"`` 与人工复核在视觉和语义上区分。 */
export function LeadRoutingPanel({ routing }: LeadRoutingPanelProps) {
  const { t } = useI18n();
  if (!routing) {
    return (
      <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.31")} source="auto">
        <NoneBlock label="routing" />
      </DetailCard>
    );
  }

  return (
    <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.32")} source="auto">
      <div className="detail-badges">
        <span className="badge badge-routing-outcome">
          {routingOutcomeLabel(routing.outcome)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.33")}>{routing.policy_version}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.34")}>{routing.routing_version}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.35")}>
          {formatDetailTimestamp(routing.created_at)}
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.36")}>
          <code>{routing.id}</code>
        </DetailRow>
      </dl>

      <div className="detail-block">
        <h3>{t("leads.app-workspace-leads-leadid-lead-detail-sections.37")}</h3>
        {routing.reasons.length === 0 ? (
          <NoneBlock label="routing-reasons" />
        ) : (
          <ul className="reason-list">
            {routing.reasons.map((reason, index) => {
              const view = presentRoutingReason(reason);
              return (
                <li key={`${view.code}-${index}`} className="reason-item">
                  <strong>{view.label}</strong>
                  <p>{view.detail}</p>
                  {view.meta.length > 0 ? (
                    <p className="reason-meta">{view.meta.join(" · ")}</p>
                  ) : null}
                  {view.code ? <code className="reason-code">{view.code}</code> : null}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </DetailCard>
  );
}

export interface LeadReviewPanelProps {
  review: LeadReview | null;
}

/** 人工复核：展示复核人、原始判定与覆盖后结论，并明确标注来源。 */
export function LeadReviewPanel({ review }: LeadReviewPanelProps) {
  const { t } = useI18n();
  if (!review) {
    return (
      <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.38")} source="manual">
        <NoneBlock label="review" />
      </DetailCard>
    );
  }

  return (
    <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.39")} source="manual">
      <div className="detail-badges">
        <span className="badge badge-review-outcome">
          {reviewOutcomeLabel(review.outcome)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.40")}>
          <code>{review.actor_membership_id}</code>
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.41")}>
          {routingOutcomeLabel(review.original_outcome)}
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.42")}>{reviewOutcomeLabel(review.outcome)}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.43")}>
          {formatDetailTimestamp(review.created_at)}
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.44")}>
          <code>{review.routing_decision_id}</code>
        </DetailRow>
      </dl>

      <div className="detail-block">
        <h3>{t("leads.app-workspace-leads-leadid-lead-detail-sections.45")}</h3>
        <p className="detail-summary">{review.reason}</p>
      </div>
    </DetailCard>
  );
}

export interface CrmWritePanelProps {
  crmWrite: LeadCrmWrite | null;
}

/** CRM 写入状态；没有任何写入记录时明确显示「暂无」。 */
export function CrmWritePanel({ crmWrite }: CrmWritePanelProps) {
  const { t } = useI18n();
  if (!crmWrite) {
    return (
      <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.46")}>
        <NoneBlock label="crm" />
      </DetailCard>
    );
  }

  return (
    <DetailCard title={t("leads.app-workspace-leads-leadid-lead-detail-sections.47")}>
      <div className="detail-badges">
        <span className={`badge badge-crm-state badge-crm-${crmWrite.state}`}>
          {crmStateLabel(crmWrite.state)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.48")}>{crmWrite.provider}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.49")}>{crmWrite.operation_type}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.50")}>
          <code>{crmWrite.state}</code>
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.51")}>{crmWrite.attempt_count}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.52")}>{crmWrite.external_id ?? t("leads.app-workspace-leads-leadid-lead-detail-sections.53")}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.54")}>{crmWrite.last_error_code ?? t("leads.app-workspace-leads-leadid-lead-detail-sections.55")}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.56")}>{crmWrite.last_error_class ?? t("leads.app-workspace-leads-leadid-lead-detail-sections.57")}</DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.58")}>
          {formatDetailTimestamp(crmWrite.submitted_at)}
        </DetailRow>
        <DetailRow label={t("leads.app-workspace-leads-leadid-lead-detail-sections.59")}>
          {formatDetailTimestamp(crmWrite.updated_at)}
        </DetailRow>
      </dl>
    </DetailCard>
  );
}
