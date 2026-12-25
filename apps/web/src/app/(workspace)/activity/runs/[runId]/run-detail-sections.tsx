"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import type {
  ActivityEvent,
  ExternalOperationSummary,
  RunActivityDetail,
  StepActivity,
} from "@clientflow/api-client";
import Link from "next/link";

import {
  formatActivityTimestamp,
  formatRunDuration,
  isFailedRunState,
  isOutcomeUnknown,
  leadHref,
  operationStateLabel,
  runSourceLabel,
  runStateLabel,
  safeErrorText,
  stepStateLabel,
  summaryEntries,
} from "@/lib/activity";

/** 运行本体摘要。 */
export function RunOverview({ run }: { run: RunActivityDetail }) {
  const { t } = useI18n();
  const input = summaryEntries(run.input_summary);

  return (
    <section className="run-section" aria-labelledby="run-overview-heading">
      <h2 id="run-overview-heading">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.1")}</h2>

      <dl className="run-definition-grid">
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.2")}</dt>
          <dd>
            <span
              className={`badge badge-run badge-run-${run.state}`}
              data-failed={isFailedRunState(run.state) ? "true" : undefined}
            >
              {runStateLabel(run.state)}
            </span>
          </dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.3")}</dt>
          <dd>{runSourceLabel(run.trigger)}</dd>
        </div>
        <div className="run-definition-wide">
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.4")}</dt>
          <dd>
            <code>{run.workflow_id}</code>
          </dd>
        </div>
        <div className="run-definition-wide">
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.5")}</dt>
          <dd>
            <code>{run.workflow_version_id}</code>
          </dd>
        </div>
        <div className="run-definition-wide">
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.6")}</dt>
          <dd>
            {run.lead_id ? (
              <Link href={leadHref(run.lead_id)}>{run.lead_id}</Link>
            ) : (
              "—"
            )}
          </dd>
        </div>
        <div className="run-definition-wide">
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.7")}</dt>
          <dd>
            <code>{run.correlation_id}</code>
          </dd>
        </div>
        <div className="run-definition-wide">
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.8")}</dt>
          <dd>{run.request_id ? <code>{run.request_id}</code> : "—"}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.9")}</dt>
          <dd>{formatActivityTimestamp(run.created_at)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.10")}</dt>
          <dd>{formatActivityTimestamp(run.started_at)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.11")}</dt>
          <dd>{formatActivityTimestamp(run.finished_at)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.12")}</dt>
          <dd>{formatRunDuration(run.started_at, run.finished_at)}</dd>
        </div>
      </dl>

      <h3>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.13")}</h3>
      {input.length === 0 ? (
        <p className="run-empty">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.14")}</p>
      ) : (
        <dl className="run-summary-grid">
          {input.map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

/** 步骤与每次追加式尝试。 */
export function RunSteps({ steps }: { steps: StepActivity[] }) {
  const { t } = useI18n();
  return (
    <section className="run-section" aria-labelledby="run-steps-heading">
      <h2 id="run-steps-heading">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.15")}</h2>

      {steps.length === 0 ? (
        <p className="run-empty">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.16")}</p>
      ) : (
        <ol className="run-step-list">
          {steps.map((step) => (
            <li key={step.id} className="run-step">
              <div className="run-step-head">
                <div>
                  <strong>{step.node_id}</strong>
                  <span className="run-step-type">{step.node_type}</span>
                </div>
                <div className="run-step-badges">
                  <span className={`badge badge-step badge-step-${step.state}`}>
                    {stepStateLabel(step.state)}
                  </span>
                  <span className="run-step-attempts">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.17")}{" "}{step.attempt_count} {t("activity.app-workspace-activity-runs-runid-run-detail-sections.18")}</span>
                </div>
              </div>

              <p className="run-step-window">
                {formatActivityTimestamp(step.started_at)} →{" "}
                {formatActivityTimestamp(step.finished_at)}
              </p>

              {step.safe_error ? (
                <p className="run-safe-error">{safeErrorText(step.safe_error)}</p>
              ) : null}

              {step.output_summary != null && Object.keys(step.output_summary).length > 0 ? (
                <details className="run-step-output">
                  <summary>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.19")}</summary>
                  <div className="run-step-output-body">
                    {Object.entries(step.output_summary).map(([key, value]) => {
                      const isEmpty =
                        (value === null) ||
                        (Array.isArray(value) && value.length === 0) ||
                        (typeof value === "object" && value !== null && Object.keys(value).length === 0);
                      return (
                        <div key={key} className="run-step-output-row">
                          <span className="run-step-output-key">{key}</span>
                          <span className="run-step-output-value">
                            {isEmpty ? (
                              value === null ? "—" : Array.isArray(value) ? "[]" : "{}"
                            ) : value === null ? (
                              "—"
                            ) : typeof value === "boolean" ? (
                              value ? t("activity.app-workspace-activity-runs-runid-run-detail-sections.20") : t("activity.app-workspace-activity-runs-runid-run-detail-sections.21")
                            ) : typeof value === "object" ? (
                              <pre
                                className="run-step-output-pre"
                                aria-label={t("activity.app-workspace-activity-runs-runid-run-detail-sections.22", { v0: key })}
                              >
                                {JSON.stringify(value, null, 2)}
                              </pre>
                            ) : (
                              String(value)
                            )}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </details>
              ) : null}

              {step.attempts.length === 0 ? (
                <p className="run-empty">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.23")}</p>
              ) : (
                <ol className="run-attempt-list">
                  {step.attempts.map((attempt) => (
                    <li key={attempt.id} className="run-attempt">
                      <div className="run-attempt-head">
                        <span>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.24")}{" "}{attempt.attempt_number} {t("activity.app-workspace-activity-runs-runid-run-detail-sections.25")}</span>
                        <span className="run-attempt-state">{attempt.state}</span>
                      </div>
                      <p className="run-attempt-window">
                        {formatActivityTimestamp(attempt.started_at)} →{" "}
                        {formatActivityTimestamp(attempt.finished_at)}
                      </p>
                      {attempt.safe_error ? (
                        <p className="run-safe-error">
                          {safeErrorText(attempt.safe_error)}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ol>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** 外部操作台账；`outcome_unknown` 必须显式可见。 */
export function RunOperations({
  operations,
}: {
  operations: ExternalOperationSummary[];
}) {
  const { t } = useI18n();
  return (
    <section className="run-section" aria-labelledby="run-operations-heading">
      <h2 id="run-operations-heading">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.26")}</h2>

      {operations.length === 0 ? (
        <p className="run-empty">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.27")}</p>
      ) : (
        <ul className="run-operation-list">
          {operations.map((operation) => {
            const unknown = isOutcomeUnknown(operation.state);
            return (
              <li
                key={operation.id}
                className={`run-operation${unknown ? " run-operation-unknown" : ""}`}
              >
                <div className="run-operation-head">
                  <div>
                    <strong>
                      {operation.provider} · {operation.operation_type}
                    </strong>
                    <code className="run-operation-id">{operation.id}</code>
                  </div>
                  <span
                    className={`badge badge-operation badge-operation-${operation.state}`}
                    data-unknown={unknown ? "true" : undefined}
                  >
                    {operationStateLabel(operation.state)}
                  </span>
                </div>

                {unknown ? (
                  <p className="run-outcome-unknown">
                    {t("activity.app-workspace-activity-runs-runid-run-detail-sections.28")}</p>
                ) : null}

                <dl className="run-operation-grid">
                  <div>
                    <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.29")}</dt>
                    <dd>{operation.attempt_count}</dd>
                  </div>
                  <div>
                    <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.30")}</dt>
                    <dd>
                      {operation.external_id ? (
                        <code>{operation.external_id}</code>
                      ) : (
                        "—"
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.31")}</dt>
                    <dd>{formatActivityTimestamp(operation.created_at)}</dd>
                  </div>
                  <div>
                    <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.32")}</dt>
                    <dd>{formatActivityTimestamp(operation.submitted_at)}</dd>
                  </div>
                  <div>
                    <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.33")}</dt>
                    <dd>{formatActivityTimestamp(operation.last_attempt_at)}</dd>
                  </div>
                  <div>
                    <dt>{t("activity.app-workspace-activity-runs-runid-run-detail-sections.34")}</dt>
                    <dd>{formatActivityTimestamp(operation.completed_at)}</dd>
                  </div>
                </dl>

                {operation.last_error ? (
                  <p className="run-safe-error">
                    {safeErrorText(operation.last_error)}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** 复核决策的中文文案（CF-140）。 */
const REVIEW_DECISION_LABELS: Record<string, string> = {
  get continue() {
    return tr("activity.app-workspace-activity-runs-runid-run-detail-sections.35");
  },
  get terminate() {
    return tr("activity.app-workspace-activity-runs-runid-run-detail-sections.36");
  },
};

function reviewDecisionLabel(state: string | null): string {
  return (state && REVIEW_DECISION_LABELS[state]) || state || tr("activity.app-workspace-activity-runs-runid-run-detail-sections.37");
}

/** 有序时间线。 */
export function RunTimeline({ events }: { events: ActivityEvent[] }) {
  const { t } = useI18n();
  return (
    <section className="run-section" aria-labelledby="run-timeline-heading">
      <h2 id="run-timeline-heading">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.38")}</h2>

      {events.length === 0 ? (
        <p className="run-empty">{t("activity.app-workspace-activity-runs-runid-run-detail-sections.39")}</p>
      ) : (
        <ol className="run-timeline">
          {events.map((event) => (
            <li key={`${event.event_id}-${event.event_type}`} className="run-timeline-item">
              <time dateTime={event.occurred_at}>
                {formatActivityTimestamp(event.occurred_at)}
              </time>
              <div className="run-timeline-body">
                <div className="run-timeline-head">
                  <code>{event.event_type}</code>
                  <span className="run-timeline-actor">
                    {event.actor.label}（{event.actor.type}）
                  </span>
                  {event.event_type === "review.decided" ? (
                    <span className="run-timeline-review">
                      {t("activity.app-workspace-activity-runs-runid-run-detail-sections.40")}{reviewDecisionLabel(event.state)}
                    </span>
                  ) : event.state ? (
                    <span className="run-timeline-state">{event.state}</span>
                  ) : null}
                </div>
                <p>{event.summary}</p>
                {event.safe_error ? (
                  <p className="run-safe-error">{safeErrorText(event.safe_error)}</p>
                ) : null}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
