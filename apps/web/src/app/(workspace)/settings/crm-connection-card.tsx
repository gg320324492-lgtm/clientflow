"use client";

import { useI18n } from "@/components/i18n-provider";

import type {
  HighLevelConnection,
  HighLevelConnectionTestResponse,
} from "@clientflow/api-client";
import { useId, useState } from "react";

import { ConnectionStatusBadge } from "@/components/connection-status-badge";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { OneTimeCredentialForm } from "@/components/one-time-credential-form";

import {
  formatIntegrationDateTime,
  HIGHLEVEL_HEALTH_LABELS,
  HIGHLEVEL_TEST_STATUS_LABELS,
  highLevelHealthState,
} from "./integration-format";

export interface CrmConnectionCardProps {
  connection: HighLevelConnection;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
  onRotate: (connectionId: string, token: string) => Promise<void>;
  onRevoke: (connectionId: string) => Promise<void>;
  onTest: (connectionId: string) => Promise<HighLevelConnectionTestResponse>;
}

type CardMode = "idle" | "rotate" | "revoke";

/**
 * 单个 GoHighLevel 连接卡片（CF-077）。
 *
 * 只展示后端读模型里的元数据：没有任何令牌或可还原凭据的字段。写操作失败时
 * 原样渲染错误（403 给出中文「没有操作权限」），不静默吞掉。
 */
export function CrmConnectionCard({
  connection,
  canManage,
  onRotate,
  onRevoke,
  onTest,
}: CrmConnectionCardProps) {
  const { t } = useI18n();
  const titleId = useId();
  const [mode, setMode] = useState<CardMode>("idle");
  const [pending, setPending] = useState<"test" | "revoke" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [testResult, setTestResult] = useState<HighLevelConnectionTestResponse | null>(null);

  const revoked = connection.status === "revoked";
  const lastTestText = connection.last_tested_at
    ? `${formatIntegrationDateTime(connection.last_tested_at)} · ${HIGHLEVEL_HEALTH_LABELS[connection.health_status]}`
    : t("settings.app-workspace-settings-crm-connection-card.1");

  async function handleTest() {
    setPending("test");
    setError(null);
    try {
      setTestResult(await onTest(connection.id));
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  async function handleRevoke() {
    setPending("revoke");
    setError(null);
    try {
      await onRevoke(connection.id);
      setTestResult(null);
      setMode("idle");
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  async function handleRotate(token: string) {
    await onRotate(connection.id, token);
    setTestResult(null);
    setMode("idle");
  }

  function open(next: CardMode) {
    setError(null);
    setMode(next);
  }

  return (
    <article className="detail-card integration-card" aria-labelledby={titleId}>
      <header className="detail-card-header">
        <div>
          <h3 id={titleId}>{connection.display_name || t("settings.app-workspace-settings-crm-connection-card.2")}</h3>
          <p className="integration-card-subtitle">
            {t("settings.app-workspace-settings-crm-connection-card.3")}{" "}{connection.location_id} {t("settings.app-workspace-settings-crm-connection-card.4")}{" "}{connection.auth_mode.toUpperCase()}
          </p>
        </div>
        <ConnectionStatusBadge state={highLevelHealthState(connection)} />
      </header>

      <dl className="detail-list">
        <div className="detail-row">
          <dt>{t("settings.app-workspace-settings-crm-connection-card.5")}</dt>
          <dd>{lastTestText}</dd>
        </div>
        {connection.last_test_error_code ? (
          <div className="detail-row">
            <dt>{t("settings.app-workspace-settings-crm-connection-card.6")}</dt>
            <dd>
              <code>{connection.last_test_error_code}</code>
            </dd>
          </div>
        ) : null}
        <div className="detail-row">
          <dt>{t("settings.app-workspace-settings-crm-connection-card.7")}</dt>
          <dd>
            {formatIntegrationDateTime(connection.rotation_due_at)}
            {connection.rotation_overdue && !revoked ? (
              <span className="badge badge-crm-needs_review integration-inline-badge">{t("settings.app-workspace-settings-crm-connection-card.8")}</span>
            ) : null}
          </dd>
        </div>
        {connection.previous_credential_active ? (
          <div className="detail-row">
            <dt>{t("settings.app-workspace-settings-crm-connection-card.9")}</dt>
            <dd>
              {t("settings.app-workspace-settings-crm-connection-card.10")}{formatIntegrationDateTime(connection.previous_credential_expires_at)} {t("settings.app-workspace-settings-crm-connection-card.11")}</dd>
          </div>
        ) : null}
        {revoked ? (
          <div className="detail-row">
            <dt>{t("settings.app-workspace-settings-crm-connection-card.12")}</dt>
            <dd>{formatIntegrationDateTime(connection.revoked_at)}{t("settings.app-workspace-settings-crm-connection-card.13")}</dd>
          </div>
        ) : null}
      </dl>

      {testResult ? (
        <p className="integration-test-result" role="status">
          {t("settings.app-workspace-settings-crm-connection-card.14")}{HIGHLEVEL_TEST_STATUS_LABELS[testResult.status]}（
          {formatIntegrationDateTime(testResult.checked_at)}）
          {testResult.latency_ms === null ? "" : t("settings.app-workspace-settings-crm-connection-card.15", { v0: testResult.latency_ms })}
          {testResult.synthetic ? t("settings.app-workspace-settings-crm-connection-card.16") : t("settings.app-workspace-settings-crm-connection-card.17")}
          {testResult.error_code ? t("settings.app-workspace-settings-crm-connection-card.18", { v0: testResult.error_code }) : ""}
        </p>
      ) : null}

      {error ? <IntegrationErrorNotice error={error} context="action" /> : null}

      {canManage && !revoked ? (
        <div className="integration-card-actions">
          <button type="button" className="button-ghost" onClick={handleTest} disabled={pending !== null}>
            {t("settings.app-workspace-settings-crm-connection-card.19")}</button>
          <button type="button" className="button-ghost" onClick={() => open("rotate")} disabled={pending !== null}>
            {t("settings.app-workspace-settings-crm-connection-card.20")}</button>
          <button type="button" className="button-ghost" onClick={() => open("revoke")} disabled={pending !== null}>
            {t("settings.app-workspace-settings-crm-connection-card.21")}</button>
        </div>
      ) : null}
      {canManage && revoked ? (
        <p className="integration-card-note">{t("settings.app-workspace-settings-crm-connection-card.22")}</p>
      ) : null}

      {mode === "rotate" ? (
        <OneTimeCredentialForm
          title={t("settings.app-workspace-settings-crm-connection-card.23")}
          credentialLabel={t("settings.app-workspace-settings-crm-connection-card.24")}
          submitLabel={t("settings.app-workspace-settings-crm-connection-card.25")}
          busyLabel={t("settings.app-workspace-settings-crm-connection-card.26")}
          onSubmit={handleRotate}
          onCancel={() => setMode("idle")}
        />
      ) : null}

      {mode === "revoke" ? (
        <div className="integration-confirm" role="group" aria-label={t("settings.app-workspace-settings-crm-connection-card.27")}>
          <p>{t("settings.app-workspace-settings-crm-connection-card.28")}</p>
          <div className="filter-actions">
            <button type="button" className="button-primary" onClick={handleRevoke} disabled={pending !== null}>
              {t("settings.app-workspace-settings-crm-connection-card.29")}</button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              {t("settings.app-workspace-settings-crm-connection-card.30")}</button>
          </div>
        </div>
      ) : null}
    </article>
  );
}
