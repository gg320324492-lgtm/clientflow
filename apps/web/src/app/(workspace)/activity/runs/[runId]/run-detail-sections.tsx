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
  const input = summaryEntries(run.input_summary);

  return (
    <section className="run-section" aria-labelledby="run-overview-heading">
      <h2 id="run-overview-heading">运行概览</h2>

      <dl className="run-definition-grid">
        <div>
          <dt>状态</dt>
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
          <dt>来源</dt>
          <dd>{runSourceLabel(run.trigger)}</dd>
        </div>
        <div>
          <dt>工作流</dt>
          <dd>
            <code>{run.workflow_id}</code>
          </dd>
        </div>
        <div>
          <dt>工作流版本</dt>
          <dd>
            <code>{run.workflow_version_id}</code>
          </dd>
        </div>
        <div>
          <dt>关联线索</dt>
          <dd>
            {run.lead_id ? (
              <Link href={leadHref(run.lead_id)}>{run.lead_id}</Link>
            ) : (
              "—"
            )}
          </dd>
        </div>
        <div>
          <dt>关联 ID</dt>
          <dd>
            <code>{run.correlation_id}</code>
          </dd>
        </div>
        <div>
          <dt>请求 ID</dt>
          <dd>{run.request_id ? <code>{run.request_id}</code> : "—"}</dd>
        </div>
        <div>
          <dt>创建时间</dt>
          <dd>{formatActivityTimestamp(run.created_at)}</dd>
        </div>
        <div>
          <dt>开始时间</dt>
          <dd>{formatActivityTimestamp(run.started_at)}</dd>
        </div>
        <div>
          <dt>结束时间</dt>
          <dd>{formatActivityTimestamp(run.finished_at)}</dd>
        </div>
        <div>
          <dt>耗时</dt>
          <dd>{formatRunDuration(run.started_at, run.finished_at)}</dd>
        </div>
      </dl>

      <h3>输入摘要</h3>
      {input.length === 0 ? (
        <p className="run-empty">暂无输入摘要。</p>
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
  return (
    <section className="run-section" aria-labelledby="run-steps-heading">
      <h2 id="run-steps-heading">步骤与尝试</h2>

      {steps.length === 0 ? (
        <p className="run-empty">该运行还没有步骤记录。</p>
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
                  <span className="run-step-attempts">尝试 {step.attempt_count} 次</span>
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
                  <summary>步骤输出（已脱敏）</summary>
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
                              value ? "是" : "否"
                            ) : typeof value === "object" ? (
                              <pre
                                className="run-step-output-pre"
                                aria-label={`${key} 的嵌套值`}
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
                <p className="run-empty">还没有尝试记录。</p>
              ) : (
                <ol className="run-attempt-list">
                  {step.attempts.map((attempt) => (
                    <li key={attempt.id} className="run-attempt">
                      <div className="run-attempt-head">
                        <span>第 {attempt.attempt_number} 次尝试</span>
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
  return (
    <section className="run-section" aria-labelledby="run-operations-heading">
      <h2 id="run-operations-heading">外部操作</h2>

      {operations.length === 0 ? (
        <p className="run-empty">该运行没有外部副作用记录。</p>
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
                    外部副作用结果未知：无法确认提供方是否已执行。在对账完成前不得重试，
                    以免重复写入。
                  </p>
                ) : null}

                <dl className="run-operation-grid">
                  <div>
                    <dt>尝试次数</dt>
                    <dd>{operation.attempt_count}</dd>
                  </div>
                  <div>
                    <dt>外部 ID</dt>
                    <dd>
                      {operation.external_id ? (
                        <code>{operation.external_id}</code>
                      ) : (
                        "—"
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt>创建时间</dt>
                    <dd>{formatActivityTimestamp(operation.created_at)}</dd>
                  </div>
                  <div>
                    <dt>提交时间</dt>
                    <dd>{formatActivityTimestamp(operation.submitted_at)}</dd>
                  </div>
                  <div>
                    <dt>最近尝试</dt>
                    <dd>{formatActivityTimestamp(operation.last_attempt_at)}</dd>
                  </div>
                  <div>
                    <dt>完成时间</dt>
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
  continue: "继续",
  terminate: "终止分支",
};

function reviewDecisionLabel(state: string | null): string {
  return (state && REVIEW_DECISION_LABELS[state]) || state || "未知";
}

/** 有序时间线。 */
export function RunTimeline({ events }: { events: ActivityEvent[] }) {
  return (
    <section className="run-section" aria-labelledby="run-timeline-heading">
      <h2 id="run-timeline-heading">时间线</h2>

      {events.length === 0 ? (
        <p className="run-empty">该运行还没有时间线事件。</p>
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
                      复核决策：{reviewDecisionLabel(event.state)}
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
