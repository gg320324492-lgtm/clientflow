"use client";
import { useI18n } from "@/components/i18n-provider";

import type { RunActivitySummary } from "@clientflow/api-client";
import Link from "next/link";

import { CopyButton } from "@/components/copy-button";
import {
  formatActivityTimestamp,
  formatRunDuration,
  isFailedRunState,
  runDetailHref,
  runSourceLabel,
  runStateLabel,
} from "@/lib/activity";

export interface ActivityRunListProps {
  runs: RunActivitySummary[];
}

/** UUID 缩略显示：只取前 8 位，完整值放在 title 与复制按钮里。 */
export function shortRunId(id: string): string {
  return id.length > 8 ? `${id.slice(0, 8)}…` : id;
}

/**
 * 活动运行列表（CF-076 / CF-207）。
 *
 * 每条运行卡片分为标题行（状态徽章 + 触发来源 + 起止/耗时）与元数据网格
 * （工作流、线索、错误码仅在存在时展示，不再出现「错误码 —」占位）。
 * UUID 缩略显示并支持复制；整行仍是指向运行详情的链接。
 */
export function ActivityRunList({ runs }: ActivityRunListProps) {
  const { t } = useI18n();
  return (
    <ul className="activity-run-list">
      {runs.map((run) => (
        <li key={run.id} className="activity-run-item">
          <Link href={runDetailHref(run.id)} className="activity-run-row">
            <span className="activity-run-head">
              <span className="activity-run-main">
                <span
                  className={`badge badge-run badge-run-${run.state}`}
                  data-failed={isFailedRunState(run.state) ? "true" : undefined}
                >
                  {runStateLabel(run.state)}
                </span>
                <span className="activity-run-title">{runSourceLabel(run.trigger)}</span>
              </span>
              <span className="activity-run-timing">
                <span className="activity-run-time">
                  <span className="activity-run-label">
                    {t("activity.app-workspace-activity-activity-run-list.1")}
                  </span>
                  {formatActivityTimestamp(run.started_at)}
                </span>
                <span className="activity-run-time">
                  <span className="activity-run-label">
                    {t("activity.app-workspace-activity-activity-run-list.2")}
                  </span>
                  {formatActivityTimestamp(run.finished_at)}
                </span>
                <span className="activity-run-duration">
                  <span className="activity-run-label">
                    {t("activity.app-workspace-activity-activity-run-list.3")}
                  </span>
                  {formatRunDuration(run.started_at, run.finished_at)}
                </span>
              </span>
            </span>

            <span className="activity-run-meta-grid">
              <span className="activity-run-meta-item">
                <span className="activity-run-label">
                  {t("activity.app-workspace-activity-activity-run-list.4")}
                </span>
                <span className="activity-run-value activity-run-id" title={run.workflow_id}>
                  {shortRunId(run.workflow_id)}
                </span>
              </span>
              {run.lead_id ? (
                <span className="activity-run-meta-item">
                  <span className="activity-run-label">
                    {t("activity.app-workspace-activity-activity-run-list.9")}
                  </span>
                  <span className="activity-run-value" title={run.lead_id}>
                    {shortRunId(run.lead_id)}
                  </span>
                </span>
              ) : (
                <span className="activity-run-meta-item">
                  <span className="activity-run-value activity-run-muted">
                    {t("activity.app-workspace-activity-activity-run-list.7")}
                  </span>
                </span>
              )}
              {run.error_code ? (
                <span className="activity-run-meta-item activity-run-meta-error">
                  <span className="activity-run-label">
                    {t("activity.app-workspace-activity-activity-run-list.5")}
                  </span>
                  <code className="activity-run-error-code">{run.error_code}</code>
                </span>
              ) : null}
              <span className="activity-run-meta-item activity-run-meta-id">
                <span className="activity-run-label">
                  {t("activity.app-workspace-activity-activity-run-list.10")}
                </span>
                <span className="activity-run-value activity-run-id" title={run.id}>
                  {shortRunId(run.id)}
                </span>
              </span>
            </span>

            <span className="activity-run-open">
              {t("activity.app-workspace-activity-activity-run-list.8")}
            </span>
          </Link>
          <span className="activity-run-copies">
            <CopyButton
              value={run.workflow_id}
              label={t("activity.app-workspace-activity-activity-run-list.4")}
            />
            {run.lead_id ? (
              <CopyButton
                value={run.lead_id}
                label={t("activity.app-workspace-activity-activity-run-list.9")}
              />
            ) : null}
            <CopyButton
              value={run.id}
              label={t("activity.app-workspace-activity-activity-run-list.10")}
            />
          </span>
        </li>
      ))}
    </ul>
  );
}
