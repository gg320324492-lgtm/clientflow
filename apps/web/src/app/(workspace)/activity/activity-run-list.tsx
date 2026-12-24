"use client";
import { useI18n } from "@/components/i18n-provider";

import type { RunActivitySummary } from "@clientflow/api-client";
import Link from "next/link";

import {
  formatActivityTimestamp,
  formatRunDuration,
  formatRunWindow,
  isFailedRunState,
  runDetailHref,
  runSourceLabel,
  runStateLabel,
} from "@/lib/activity";

export interface ActivityRunListProps {
  runs: RunActivitySummary[];
}

/**
 * 活动运行列表（CF-076）。
 *
 * 整行是进入运行详情的链接；状态与来源使用不同徽标，失败状态才着色。
 * 列表响应目前不含错误码；`error_code` 若有值则展示，否则显示占位符，
 * 具体安全错误在详情页展示。
 */
export function ActivityRunList({ runs }: ActivityRunListProps) {
  const { t } = useI18n();
  return (
    <ul className="activity-run-list">
      {runs.map((run) => (
        <li key={run.id}>
          <Link href={runDetailHref(run.id)} className="activity-run-row">
            <span className="activity-run-main">
              <span
                className={`badge badge-run badge-run-${run.state}`}
                data-failed={isFailedRunState(run.state) ? "true" : undefined}
              >
                {runStateLabel(run.state)}
              </span>
              <span className="activity-run-id" title={run.id}>
                {run.id}
              </span>
              <span className="activity-run-source">{runSourceLabel(run.trigger)}</span>
            </span>

            <span className="activity-run-times">
              <span>
                <span className="activity-run-label">{t("activity.app-workspace-activity-activity-run-list.1")}</span>
                {formatActivityTimestamp(run.started_at)}
              </span>
              <span>
                <span className="activity-run-label">{t("activity.app-workspace-activity-activity-run-list.2")}</span>
                {formatActivityTimestamp(run.finished_at)}
              </span>
              <span>
                <span className="activity-run-label">{t("activity.app-workspace-activity-activity-run-list.3")}</span>
                {formatRunDuration(run.started_at, run.finished_at)}
              </span>
            </span>

            <span className="activity-run-meta">
              <span>
                <span className="activity-run-label">{t("activity.app-workspace-activity-activity-run-list.4")}</span>
                <code>{run.workflow_id}</code>
              </span>
              <span>
                <span className="activity-run-label">{t("activity.app-workspace-activity-activity-run-list.5")}</span>
                <code>{run.error_code ?? "—"}</code>
              </span>
              <span className="activity-run-window" title={formatRunWindow(run.started_at, run.finished_at)}>
                {run.lead_id ? t("activity.app-workspace-activity-activity-run-list.6", { v0: run.lead_id }) : t("activity.app-workspace-activity-activity-run-list.7")}
              </span>
            </span>

            <span className="activity-run-open" aria-hidden="true">
              {t("activity.app-workspace-activity-activity-run-list.8")}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
