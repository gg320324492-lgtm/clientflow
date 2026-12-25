"use client";

import { useI18n } from "@/components/i18n-provider";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";

import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { useToast } from "@/components/toast-provider";
import { isFailedRunState } from "@/lib/activity";
import {
  activeVersionLabel,
  automationPauseAction,
  automationStatusLabel,
  AUTOMATION_ACTIVE_NOTICE,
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
 * 单条自动化的状态卡片（CF-075 / CF-207）。
 *
 * 卡片只展示后端读模型：定义状态、活动版本、最近一次运行。写操作成功后用
 * 服务端返回的定义替换本行；失败时原样渲染错误（403 给出中文「没有操作
 * 权限」），不做乐观更新。最近一次运行以结构化字段网格呈现（状态 / 版本 /
 * 起始 / 结束 / 耗时 / 详情）。暂停前先经过一步内联确认。
 *
 * 最近一次运行的展示只取决于运行自身：暂停自动化不会改动它，所以进行中的
 * 运行在暂停后仍显示为推进。
 */
export function AutomationCard({ row, canManage, onPause, onResume }: AutomationCardProps) {
  const { t } = useI18n();
  const { notify } = useToast();
  const titleId = useId();
  const confirmHintId = useId();
  const [pending, setPending] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLDivElement>(null);

  // 内联确认打开时把焦点移入确认区，保证键盘用户不失去上下文。
  useEffect(() => {
    if (confirming) {
      confirmRef.current?.focus();
    }
  }, [confirming]);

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
      setConfirming(false);
      notify(action === "pause" ? AUTOMATION_PAUSED_NOTICE : AUTOMATION_ACTIVE_NOTICE);
    } catch (error) {
      setActionError(error);
      setConfirming(false);
    } finally {
      setPending(false);
    }
  }

  function handlePrimaryClick() {
    if (action === "pause") {
      setConfirming(true);
      return;
    }
    void handleAction();
  }

  /** 取消内联确认并把焦点还给触发按钮（Esc 与「取消」共用）。 */
  function cancelConfirm() {
    setConfirming(false);
    window.setTimeout(() => triggerRef.current?.focus(), 0);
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
        <div className="detail-row detail-row-stack">
          <dt>{t("automations.app-workspace-automations-automation-card.2")}</dt>
          <dd>
            {runView ? (
              <div className="automation-last-run-panel">
                <div className="automation-last-run-head">
                  <span
                    className={`badge badge-run badge-run-${runView.state}`}
                    data-failed={isFailedRunState(runView.state) ? "true" : undefined}
                  >
                    {runView.stateLabel}
                  </span>
                  <span className="automation-last-run-progress">{runView.progressText}</span>
                </div>
                <dl className="automation-last-run-grid">
                  <div>
                    <dt>{t("automations.app-workspace-automations-automation-card.15")}</dt>
                    <dd>{runView.pinnedText}</dd>
                  </div>
                  <div>
                    <dt>{t("automations.app-workspace-automations-automation-card.16")}</dt>
                    <dd className="automation-last-run-time">{runView.startedText}</dd>
                  </div>
                  <div>
                    <dt>{t("automations.app-workspace-automations-automation-card.17")}</dt>
                    <dd className="automation-last-run-time">
                      {runView.inFlight ? "—" : runView.finishedText}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("automations.app-workspace-automations-automation-card.18")}</dt>
                    <dd className="automation-last-run-duration">{runView.durationText}</dd>
                  </div>
                </dl>
                <Link href={runView.href} className="automation-last-run-link">
                  {t("automations.app-workspace-automations-automation-card.5")}
                </Link>
              </div>
            ) : (
              <span className="automation-last-run-empty">
                {t("automations.app-workspace-automations-automation-card.6")}
              </span>
            )}
          </dd>
        </div>
      </dl>

      <p className="automation-editor-link">
        <Link href={`/automations/${definition.id}/editor`}>
          {t("automations.app-workspace-automations-automation-card.7")}
        </Link>
      </p>

      {paused ? (
        <p className="automation-status-note automation-status-note-paused" role="status">
          {AUTOMATION_PAUSED_NOTICE}
        </p>
      ) : null}

      <IntegrationErrorNotice error={row.detailError} context="load" subject={t("automations.app-workspace-automations-automation-card.8")} />
      <IntegrationErrorNotice error={row.lastRunError} context="load" subject={t("automations.app-workspace-automations-automation-card.9")} />

      {canManage && action ? (
        confirming ? (
          <div
            ref={confirmRef}
            className="confirm-strip"
            role="group"
            tabIndex={-1}
            aria-label={t("automations.app-workspace-automations-automation-card.13")}
            aria-describedby={confirmHintId}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                event.preventDefault();
                cancelConfirm();
              }
            }}
          >
            <p id={confirmHintId} className="confirm-strip-hint">
              {t("automations.app-workspace-automations-automation-card.14")}
            </p>
            <div className="confirm-strip-actions">
              <button
                type="button"
                className="button-danger"
                onClick={() => void handleAction()}
                disabled={pending}
              >
                {pending ? (
                  <span className="button-pending">
                    <span className="spinner spinner-sm" aria-hidden="true" />
                    {t("automations.app-workspace-automations-automation-card.10")}
                  </span>
                ) : (
                  t("automations.app-workspace-automations-automation-card.13")
                )}
              </button>
              <button
                type="button"
                className="button-ghost"
                onClick={cancelConfirm}
                disabled={pending}
              >
                {t("common.cancel")}
              </button>
            </div>
          </div>
        ) : (
          <div className="integration-card-actions">
            <button
              ref={triggerRef}
              type="button"
              className={action === "pause" ? "button-secondary" : "button-primary"}
              onClick={handlePrimaryClick}
              disabled={pending}
            >
              {pending ? (
                <span className="button-pending">
                  <span className="spinner spinner-sm" aria-hidden="true" />
                  {t("automations.app-workspace-automations-automation-card.10")}
                </span>
              ) : action === "pause" ? (
                t("automations.app-workspace-automations-automation-card.11")
              ) : (
                t("automations.app-workspace-automations-automation-card.12")
              )}
            </button>
          </div>
        )
      ) : null}
      <IntegrationErrorNotice error={actionError} context="action" />
    </article>
  );
}
