"use client";
import { useI18n } from "@/components/i18n-provider";

import type { LeadActivityEvent } from "@clientflow/api-client";

import { EmptyState, ErrorState, LoadingState } from "@/components/async-state";
import { presentApiError } from "@/lib/api-errors";
import {
  activityPayloadEntries,
  activityTypeLabel,
  actorTypeLabel,
  formatDetailTimestamp,
} from "@/lib/lead-detail";

export interface LeadActivityTimelineProps {
  status: "loading" | "loaded" | "error";
  events: LeadActivityEvent[];
  hasMore: boolean;
  error: unknown;
  loadingMore: boolean;
  moreError: unknown;
  onRetry: () => void;
  onLoadMore: () => void;
}

/** 活动时间线：服务端倒序事件，游标分页追加，错误可按区块重试。 */
export function LeadActivityTimeline({
  status,
  events,
  hasMore,
  error,
  loadingMore,
  moreError,
  onRetry,
  onLoadMore,
}: LeadActivityTimelineProps) {
  const { t } = useI18n();
  if (status === "loading") {
    return <LoadingState label={t("leads.app-workspace-leads-leadid-lead-activity-timeline.1")} />;
  }

  if (status === "error") {
    const presentation = presentApiError(error);
    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={
          presentation.action === "sign-in" ? (
            <a href="/login">{t("leads.app-workspace-leads-leadid-lead-activity-timeline.2")}</a>
          ) : (
            <button type="button" onClick={onRetry}>
              {t("leads.app-workspace-leads-leadid-lead-activity-timeline.3")}</button>
          )
        }
      />
    );
  }

  if (events.length === 0) {
    return <EmptyState title={t("leads.app-workspace-leads-leadid-lead-activity-timeline.4")} description={t("leads.app-workspace-leads-leadid-lead-activity-timeline.5")} />;
  }

  const morePresentation = moreError ? presentApiError(moreError) : null;

  return (
    <div className="timeline-wrap">
      <ol className="timeline">
        {events.map((event) => {
          const payload = activityPayloadEntries(event.payload_metadata);
          return (
            <li key={event.id} className="timeline-item">
              <div className="timeline-marker" aria-hidden="true" />
              <div className="timeline-body">
                <div className="timeline-head">
                  <strong>{activityTypeLabel(event.activity_type)}</strong>
                  <span className="timeline-type">{event.activity_type}</span>
                  <time dateTime={event.occurred_at}>
                    {formatDetailTimestamp(event.occurred_at)}
                  </time>
                </div>
                {event.summary ? <p>{event.summary}</p> : null}
                <p className="timeline-actor">
                  {t("leads.app-workspace-leads-leadid-lead-activity-timeline.6")}{actorTypeLabel(event.actor_type)}
                  {event.actor_id ? (
                    <>
                      {" "}
                      · <code>{event.actor_id}</code>
                    </>
                  ) : null}
                </p>
                {payload.length > 0 ? (
                  <details className="timeline-payload">
                    <summary>{t("leads.app-workspace-leads-leadid-lead-activity-timeline.7")}</summary>
                    <dl className="detail-list detail-list-compact">
                      {payload.map((entry) => (
                        <div key={entry.key} className="detail-row">
                          <dt>{entry.key}</dt>
                          <dd>{entry.value}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>

      {morePresentation ? (
        <p className="timeline-more-error" role="alert">
          {morePresentation.title}：{morePresentation.message}
        </p>
      ) : null}

      {hasMore ? (
        <div className="leads-pager">
          <button
            type="button"
            className="button-ghost"
            onClick={onLoadMore}
            disabled={loadingMore}
          >
            {loadingMore ? t("leads.app-workspace-leads-leadid-lead-activity-timeline.8") : t("leads.app-workspace-leads-leadid-lead-activity-timeline.9")}
          </button>
        </div>
      ) : null}
    </div>
  );
}
