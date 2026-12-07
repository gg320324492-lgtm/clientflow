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
  return (
    <p className="detail-empty" data-testid={`empty-${label}`}>
      暂无
    </p>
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
  return (
    <section className="detail-card" data-source={source}>
      <header className="detail-card-header">
        <h2>{title}</h2>
        {source === "auto" ? <span className="detail-source">自动判定</span> : null}
        {source === "manual" ? <span className="detail-source">人工复核</span> : null}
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
  return (
    <DetailCard title="线索概览">
      <div className="detail-contact">
        <h3>{contact.display_name}</h3>
        <p className="detail-contact-company">{contact.company ?? "未填写公司"}</p>
      </div>

      <div className="detail-badges">
        <span
          className={`badge badge-qualification-${lead.qualification_state}`}
          title="资格状态"
        >
          资格状态：{qualificationLabel(lead.qualification_state)}
        </span>
        <span className="badge badge-lifecycle" title="生命周期状态">
          生命周期：{lifecycleLabel(lead.lifecycle_state)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label="线索 ID">
          <code>{lead.id}</code>
        </DetailRow>
        <DetailRow label="来源">{lead.source}</DetailRow>
        <DetailRow label="外部 ID">{lead.source_external_id ?? "暂无"}</DetailRow>
        <DetailRow label="消息摘要">{lead.message_summary ?? "暂无"}</DetailRow>
        <DetailRow label="分配成员">
          {lead.assigned_membership_id ? (
            <code>{lead.assigned_membership_id}</code>
          ) : (
            "未分配"
          )}
        </DetailRow>
        <DetailRow label="创建时间">{formatDetailTimestamp(lead.created_at)}</DetailRow>
        <DetailRow label="更新时间">{formatDetailTimestamp(lead.updated_at)}</DetailRow>
      </dl>
    </DetailCard>
  );
}

export interface LeadExtractionPanelProps {
  extraction: LeadExtraction | null;
}

/** 最新抽取结果：版本、模型、证据字段与摘要，全部来自服务端。 */
export function LeadExtractionPanel({ extraction }: LeadExtractionPanelProps) {
  if (!extraction) {
    return (
      <DetailCard title="最新抽取结果">
        <NoneBlock label="extraction" />
      </DetailCard>
    );
  }

  const fields = extractionFields(extraction.extraction);

  return (
    <DetailCard title="最新抽取结果">
      <div className="detail-badges">
        <span className="badge badge-version">版本 v{extraction.version}</span>
        <span className="badge badge-lifecycle">{extraction.provider}</span>
        <span className="badge badge-lifecycle">{extraction.model_id}</span>
      </div>

      <dl className="detail-list">
        <DetailRow label="Prompt 版本">{extraction.prompt_version}</DetailRow>
        <DetailRow label="Schema 版本">{extraction.schema_version}</DetailRow>
        <DetailRow label="摘要策略版本">
          {extraction.summary_strategy_version}
        </DetailRow>
        <DetailRow label="生成时间">
          {formatDetailTimestamp(extraction.created_at)}
        </DetailRow>
        <DetailRow label="延迟">{extraction.latency_ms} ms</DetailRow>
        <DetailRow label="Token 用量">
          {extraction.input_tokens === null && extraction.output_tokens === null
            ? "暂无"
            : `输入 ${extraction.input_tokens ?? "暂无"} / 输出 ${
                extraction.output_tokens ?? "暂无"
              }`}
        </DetailRow>
      </dl>

      <div className="detail-block">
        <h3>摘要</h3>
        <p className="detail-summary">{extraction.summary}</p>
      </div>

      <div className="detail-block">
        <h3>证据字段</h3>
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
  if (!routing) {
    return (
      <DetailCard title="最新路由判定" source="auto">
        <NoneBlock label="routing" />
      </DetailCard>
    );
  }

  return (
    <DetailCard title="最新路由判定" source="auto">
      <div className="detail-badges">
        <span className="badge badge-routing-outcome">
          {routingOutcomeLabel(routing.outcome)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label="策略版本">{routing.policy_version}</DetailRow>
        <DetailRow label="路由版本">{routing.routing_version}</DetailRow>
        <DetailRow label="判定时间">
          {formatDetailTimestamp(routing.created_at)}
        </DetailRow>
        <DetailRow label="判定记录">
          <code>{routing.id}</code>
        </DetailRow>
      </dl>

      <div className="detail-block">
        <h3>判定理由</h3>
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
  if (!review) {
    return (
      <DetailCard title="最新人工复核" source="manual">
        <NoneBlock label="review" />
      </DetailCard>
    );
  }

  return (
    <DetailCard title="最新人工复核" source="manual">
      <div className="detail-badges">
        <span className="badge badge-review-outcome">
          {reviewOutcomeLabel(review.outcome)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label="复核人（成员 ID）">
          <code>{review.actor_membership_id}</code>
        </DetailRow>
        <DetailRow label="原始自动判定">
          {routingOutcomeLabel(review.original_outcome)}
        </DetailRow>
        <DetailRow label="复核结论">{reviewOutcomeLabel(review.outcome)}</DetailRow>
        <DetailRow label="复核时间">
          {formatDetailTimestamp(review.created_at)}
        </DetailRow>
        <DetailRow label="关联路由记录">
          <code>{review.routing_decision_id}</code>
        </DetailRow>
      </dl>

      <div className="detail-block">
        <h3>复核理由</h3>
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
  if (!crmWrite) {
    return (
      <DetailCard title="CRM 写入状态">
        <NoneBlock label="crm" />
      </DetailCard>
    );
  }

  return (
    <DetailCard title="CRM 写入状态">
      <div className="detail-badges">
        <span className={`badge badge-crm-state badge-crm-${crmWrite.state}`}>
          {crmStateLabel(crmWrite.state)}
        </span>
      </div>

      <dl className="detail-list">
        <DetailRow label="服务商">{crmWrite.provider}</DetailRow>
        <DetailRow label="操作类型">{crmWrite.operation_type}</DetailRow>
        <DetailRow label="状态码">
          <code>{crmWrite.state}</code>
        </DetailRow>
        <DetailRow label="尝试次数">{crmWrite.attempt_count}</DetailRow>
        <DetailRow label="外部 ID">{crmWrite.external_id ?? "暂无"}</DetailRow>
        <DetailRow label="错误码">{crmWrite.last_error_code ?? "暂无"}</DetailRow>
        <DetailRow label="错误分类">{crmWrite.last_error_class ?? "暂无"}</DetailRow>
        <DetailRow label="提交时间">
          {formatDetailTimestamp(crmWrite.submitted_at)}
        </DetailRow>
        <DetailRow label="更新时间">
          {formatDetailTimestamp(crmWrite.updated_at)}
        </DetailRow>
      </dl>
    </DetailCard>
  );
}
