"use client";

import { useI18n } from "@/components/i18n-provider";

import Link from "next/link";
import { useId, useState } from "react";

import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { isFailedRunState } from "@/lib/activity";
import {
  activeVersionLabel,
  automationPauseAction,
  automationStatusLabel,
  AUTOMATION_PAUSED_NOTICE,
  describeLastRun,
} from "@/lib/automations";

import type { AutomationRow } from "./automation-list-section";

export interface AutomationCardProps {
  row: AutomationRow;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
  onPause: (workflowId: string) => Promise<void>;
  onResume: (workflowId: string) => Promise<void>;
}

/**
 * 单条自动化的状态卡片（CF-075）。
 *
 * 卡片只展示后端读模型：定义状态、活动版本、最近一次运行。写操作成功后用
 * 服务端返回的定义替换本行；失败时原样渲染错误（403 给出中文「没有操作
 * 权限」），不做乐观更新。
 *
 * 最近一次运行的展示只取决于运行自身：暂停自动化不会改动它，所以进行中的
 * 运行在暂停后仍显示为推进。
 */
export function AutomationCard({ row, canManage, onPause, onResume }: AutomationCardProps) {
  const { t } = useI18n();
  const titleId = useId();
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const { definition, detail, lastRun } = row;
  const action = automationPauseAction(definition.status);
  const runView = lastRun ? describeLastRun(lastRun, detail?.versions ?? null) : null;
  const paused = definition.status === "paused";

  async function handleAction() {
    if (!action) {
      return;
    }
    setPending(true);
    setActionError(null);
    try {
      await (action === "pause" ? onPause(definition.id) : onResume(definition.id));
    } catch (error) {
      setActionError(error);
    } finally {
      setPending(false);
    }
  }

  return (
    <article
      className="detail-card integration-card automation-card"
      aria-labelledby={titleId}
      data-automation-status={definition.status}
    >
      <header className="detail-card-header">
        <div>
          <h3 id={titleId}>{definition.name}</h3>
          <p className="integration-card-subtitle">
            <code className="automation-key">{definition.key}</code>
          </p>
        </div>
        <span className={`badge badge-automation badge-automation-${definition.status}`}>
          {automationStatusLabel(definition.status)}
        </span>
      </header>

      <dl className="detail-list">
        <div className="detail-row">
          <dt>{t("automations.app-workspace-automations-automation-card.1")}</dt>
          <dd>{activeVersionLabel(detail, definition.active_version_id)}</dd>
        </div>
        <div className="detail-row">
          <dt>{t("automations.app-workspace-automations-automation-card.2")}</dt>
          <dd>
            {runView ? (
              <span className="automation-last-run">
                <span
                  className={`badge badge-run badge-run-${runView.state}`}
                  data-failed={isFailedRunState(runView.state) ? "true" : undefined}
                >
                  {runView.stateLabel}
                </span>
                <span className="automation-last-run-progress">{runView.progressText}</span>
                <span className="automation-last-run-version">{runView.pinnedText}</span>
                <span className="automation-last-run-time">
                  {t("automations.app-workspace-automations-automation-card.3")}{" "}{runView.startedText}
                  {runView.inFlight ? "" : t("automations.app-workspace-automations-automation-card.4", { v0: runView.finishedText })}
                </span>
                <Link href={runView.href} className="automation-last-run-link">
                  {t("automations.app-workspace-automations-automation-card.5")}</Link>
              </span>
            ) : (
              t("automations.app-workspace-automations-automation-card.6")
            )}
          </dd>
        </div>
      </dl>

      <p className="automation-editor-link">
        <Link href={`/automations/${definition.id}/editor`}>{t("automations.app-workspace-automations-automation-card.7")}</Link>
      </p>

      {paused ? (
        <p className="automation-status-note automation-status-note-paused" role="status">
          {AUTOMATION_PAUSED_NOTICE}
        </p>
      ) : null}

      <IntegrationErrorNotice error={row.detailError} context="load" subject={t("automations.app-workspace-automations-automation-card.8")} />
      <IntegrationErrorNotice error={row.lastRunError} context="load" subject={t("automations.app-workspace-automations-automation-card.9")} />

      {canManage && action ? (
        <div className="integration-card-actions">
          <button
            type="button"
            className={action === "pause" ? "button-ghost" : "button-primary"}
            onClick={handleAction}
            disabled={pending}
          >
            {pending ? t("automations.app-workspace-automations-automation-card.10") : action === "pause" ? t("automations.app-workspace-automations-automation-card.11") : t("automations.app-workspace-automations-automation-card.12")}
          </button>
        </div>
      ) : null}
      <IntegrationErrorNotice error={actionError} context="action" />
    </article>
  );
}
