"use client";

import { useI18n } from "@/components/i18n-provider";

import type {
  ApiClient,
  ReviewQueueItem,
  ReviewResolutionRecord,
} from "@clientflow/api-client";
import Link from "next/link";

import { leadDetailHref } from "@/lib/navigation";
import {
  formatReviewEnteredAt,
  reviewOutcomeLabel,
  reviewReasonEntries,
} from "@/lib/review-queue";

import { ReviewOverrideForm } from "./review-override-form";

export interface ReviewQueueItemCardProps {
  item: ReviewQueueItem;
  expanded: boolean;
  /** 仅用于按钮可见性；服务端仍以 `review:resolve` 为安全边界。 */
  canResolve: boolean;
  client: ApiClient;
  onToggle: (routingDecisionId: string) => void;
  onResolved: (
    record: ReviewResolutionRecord,
    item: ReviewQueueItem,
  ) => void;
}

function reasonKey(reason: Record<string, unknown>, index: number): string {
  const code = reason.code;
  const ruleId = reason.rule_id;
  const label = typeof code === "string" ? code : typeof ruleId === "string" ? ruleId : "reason";
  return `${label}-${index}`;
}

/**
 * 队列中的一条待复核线索。
 *
 * 摘要信息始终可见；判定理由、命中规则与人工复核表单在展开后显示。
 * 线索链接只使用 `/leads/{lead_id}` 路由，不依赖详情页的实现细节。
 */
export function ReviewQueueItemCard({
  item,
  expanded,
  canResolve,
  client,
  onToggle,
  onResolved,
}: ReviewQueueItemCardProps) {
  const { t } = useI18n();
  const detailId = `review-detail-${item.routing_decision_id}`;

  return (
    <article className="review-item">
      <header className="review-item-head">
        <div className="review-item-identity">
          <span className={`badge badge-review badge-review-${item.outcome}`}>
            {reviewOutcomeLabel(item.outcome)}
          </span>
          <Link className="review-item-lead" href={leadDetailHref(item.lead_id)}>
            {t("reviews.app-workspace-reviews-review-queue-item.1")}{" "}{item.lead_id}
          </Link>
          <span className="review-item-source">{t("reviews.app-workspace-reviews-review-queue-item.2")}{item.source}</span>
        </div>
        <time className="review-item-entered" dateTime={item.entered_at}>
          {t("reviews.app-workspace-reviews-review-queue-item.3")}{formatReviewEnteredAt(item.entered_at)}
        </time>
      </header>

      <p className="review-item-summary">{item.extraction_summary || t("reviews.app-workspace-reviews-review-queue-item.4")}</p>

      <dl className="review-meta-grid">
        <div>
          <dt>{t("reviews.app-workspace-reviews-review-queue-item.5")}</dt>
          <dd>
            {reviewOutcomeLabel(item.outcome)} <code>{item.outcome}</code>
          </dd>
        </div>
        <div>
          <dt>{t("reviews.app-workspace-reviews-review-queue-item.6")}</dt>
          <dd>
            <code>{item.policy_version}</code>
          </dd>
        </div>
        <div>
          <dt>{t("reviews.app-workspace-reviews-review-queue-item.7")}</dt>
          <dd>
            <code>{item.routing_version}</code>
          </dd>
        </div>
        <div>
          <dt>{t("reviews.app-workspace-reviews-review-queue-item.8")}</dt>
          <dd>
            <code>{item.routing_decision_id}</code>
          </dd>
        </div>
      </dl>

      <p className="review-matched-rules">
        <span className="review-matched-label">{t("reviews.app-workspace-reviews-review-queue-item.9")}</span>
        {item.matched_rule_ids.length > 0 ? (
          item.matched_rule_ids.map((ruleId) => (
            <code key={ruleId} className="review-rule-id">
              {ruleId}
            </code>
          ))
        ) : (
          <span className="lead-subtle">{t("reviews.app-workspace-reviews-review-queue-item.10")}</span>
        )}
      </p>

      <button
        type="button"
        className="button-ghost review-expand"
        aria-expanded={expanded}
        aria-controls={detailId}
        onClick={() => onToggle(item.routing_decision_id)}
      >
        {expanded ? t("reviews.app-workspace-reviews-review-queue-item.11") : t("reviews.app-workspace-reviews-review-queue-item.12")}
      </button>

      {expanded ? (
        <section id={detailId} className="review-item-detail" aria-label={t("reviews.app-workspace-reviews-review-queue-item.13")}>
          <h3>{t("reviews.app-workspace-reviews-review-queue-item.14")}</h3>
          {item.reasons.length > 0 ? (
            <ol className="review-reason-list">
              {item.reasons.map((reason, index) => (
                <li key={reasonKey(reason, index)}>
                  <dl className="review-reason">
                    {reviewReasonEntries(reason).map((entry) => (
                      <div key={entry.key}>
                        <dt>{entry.label}</dt>
                        <dd>{entry.value}</dd>
                      </div>
                    ))}
                  </dl>
                </li>
              ))}
            </ol>
          ) : (
            <p className="lead-subtle">{t("reviews.app-workspace-reviews-review-queue-item.15")}</p>
          )}

          {canResolve ? (
            <ReviewOverrideForm item={item} client={client} onResolved={(record) => onResolved(record, item)} />
          ) : (
            <p className="review-readonly-note">
              {t("reviews.app-workspace-reviews-review-queue-item.16")}</p>
          )}
        </section>
      ) : null}
    </article>
  );
}