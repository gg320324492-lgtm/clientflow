"use client";

import { useI18n } from "@/components/i18n-provider";

import type {
  EmailConnection,
  EmailConnectionTestResponse,
  EmailSender,
} from "@clientflow/api-client";
import { useId, useState, type FormEvent } from "react";

import { ConnectionStatusBadge } from "@/components/connection-status-badge";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { OneTimeCredentialForm } from "@/components/one-time-credential-form";

import {
  EMAIL_PROVIDER_LABELS,
  EMAIL_REGION_LABELS,
  emailHealthState,
  formatIntegrationDateTime,
  SENDER_VERIFICATION_LABELS,
} from "./integration-format";

/** 登记发件人的表单草稿；可选项留空时以 ``null`` 提交。 */
export interface SenderDraft {
  from_address: string;
  domain: string;
  from_name: string | null;
  reply_to: string | null;
}

const EMPTY_SENDER_DRAFT: SenderDraft = {
  from_address: "",
  domain: "",
  from_name: "",
  reply_to: "",
};

export interface EmailConnectionCardProps {
  connection: EmailConnection;
  /** 本次会话中登记的发件人；后端没有发件人列表查询接口。 */
  senders: readonly EmailSender[];
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
  onRotate: (connectionId: string, credential: string) => Promise<void>;
  onTest: (connectionId: string) => Promise<EmailConnectionTestResponse>;
  onRegisterSender: (connectionId: string, draft: SenderDraft) => Promise<void>;
  onVerifySender: (senderId: string) => Promise<void>;
}

type CardMode = "idle" | "rotate" | "sender";

/**
 * 单个邮件连接卡片（CF-077）。
 *
 * 只展示后端读模型：供应商、区域、状态与凭据指纹——凭据本体永不出现。
 * 发件人身份可以登记与验证；本页没有任何发送入口。
 */
export function EmailConnectionCard({
  connection,
  senders,
  canManage,
  onRotate,
  onTest,
  onRegisterSender,
  onVerifySender,
}: EmailConnectionCardProps) {
  const { t } = useI18n();
  const formId = useId();
  const titleId = `${formId}-title`;
  const [mode, setMode] = useState<CardMode>("idle");
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [testResult, setTestResult] = useState<EmailConnectionTestResponse | null>(null);
  const [senderDraft, setSenderDraft] = useState<SenderDraft>(EMPTY_SENDER_DRAFT);
  const [senderValidation, setSenderValidation] = useState<string | null>(null);

  const lastTestText = connection.last_tested_at
    ? formatIntegrationDateTime(connection.last_tested_at)
    : t("settings.app-workspace-settings-email-connection-card.1");

  function open(next: CardMode) {
    setError(null);
    setSenderValidation(null);
    setMode(next);
  }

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

  async function handleRotate(credential: string) {
    await onRotate(connection.id, credential);
    setTestResult(null);
    setMode("idle");
  }

  async function handleRegisterSender(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending !== null) {
      return;
    }
    if (!senderDraft.from_address.trim()) {
      setSenderValidation(t("settings.app-workspace-settings-email-connection-card.2"));
      return;
    }
    if (!senderDraft.domain.trim()) {
      setSenderValidation(t("settings.app-workspace-settings-email-connection-card.3"));
      return;
    }
    setSenderValidation(null);
    setError(null);
    setPending("sender");
    try {
      await onRegisterSender(connection.id, {
        from_address: senderDraft.from_address.trim(),
        domain: senderDraft.domain.trim(),
        from_name: senderDraft.from_name?.trim() || null,
        reply_to: senderDraft.reply_to?.trim() || null,
      });
      setSenderDraft(EMPTY_SENDER_DRAFT);
      setMode("idle");
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  async function handleVerify(senderId: string) {
    setPending(`verify:${senderId}`);
    setError(null);
    try {
      await onVerifySender(senderId);
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  return (
    <article className="detail-card integration-card" aria-labelledby={titleId}>
      <header className="detail-card-header">
        <div>
          <h3 id={titleId}>
            {EMAIL_PROVIDER_LABELS[connection.provider]} · {EMAIL_REGION_LABELS[connection.region]}
          </h3>
          <p className="integration-card-subtitle">
            {t("settings.app-workspace-settings-email-connection-card.4")}{" "}<code>{connection.credential_fingerprint}</code>
          </p>
        </div>
        <ConnectionStatusBadge state={emailHealthState(connection)} />
      </header>

      <dl className="detail-list">
        <div className="detail-row">
          <dt>{t("settings.app-workspace-settings-email-connection-card.5")}</dt>
          <dd>{lastTestText}</dd>
        </div>
        {connection.last_test_error_code ? (
          <div className="detail-row">
            <dt>{t("settings.app-workspace-settings-email-connection-card.6")}</dt>
            <dd>
              <code>{connection.last_test_error_code}</code>
            </dd>
          </div>
        ) : null}
        <div className="detail-row">
          <dt>{t("settings.app-workspace-settings-email-connection-card.7")}</dt>
          <dd>{senders.length > 0 ? t("settings.app-workspace-settings-email-connection-card.8", { v0: senders.length }) : t("settings.app-workspace-settings-email-connection-card.9")}</dd>
        </div>
      </dl>

      {testResult ? (
        <p className="integration-test-result" role="status">
          {t("settings.app-workspace-settings-email-connection-card.10")}{testResult.reachable ? t("settings.app-workspace-settings-email-connection-card.11") : t("settings.app-workspace-settings-email-connection-card.12")}（
          {formatIntegrationDateTime(testResult.checked_at)}）
          {testResult.latency_ms === null ? "" : t("settings.app-workspace-settings-email-connection-card.13", { v0: testResult.latency_ms })}
          {testResult.synthetic ? t("settings.app-workspace-settings-email-connection-card.14") : t("settings.app-workspace-settings-email-connection-card.15")}
          {testResult.error_code ? t("settings.app-workspace-settings-email-connection-card.16", { v0: testResult.error_code }) : ""}
        </p>
      ) : null}

      {senders.length > 0 ? (
        <ul className="integration-sender-list">
          {senders.map((sender) => (
            <li key={sender.id} className="integration-sender">
              <div className="integration-sender-main">
                <strong>{sender.from_address}</strong>
                <span className={`badge badge-sender-${sender.verification_status}`}>
                  {SENDER_VERIFICATION_LABELS[sender.verification_status]}
                </span>
                {sender.send_ready ? (
                  <span className="badge badge-health-verified" title={t("settings.app-workspace-settings-email-connection-card.17")}>
                    {t("settings.app-workspace-settings-email-connection-card.18")}</span>
                ) : null}
                <p className="integration-sender-meta">
                  {t("settings.app-workspace-settings-email-connection-card.19")}{" "}{sender.domain}
                  {sender.from_name ? ` · ${sender.from_name}` : ""}
                  {sender.reply_to ? t("settings.app-workspace-settings-email-connection-card.20", { v0: sender.reply_to }) : ""}
                </p>
                {sender.last_verification_error_code ? (
                  <p className="integration-sender-meta">
                    {t("settings.app-workspace-settings-email-connection-card.21")}<code>{sender.last_verification_error_code}</code>
                  </p>
                ) : null}
              </div>
              {canManage ? (
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => void handleVerify(sender.id)}
                  disabled={pending !== null}
                >
                  {t("settings.app-workspace-settings-email-connection-card.22")}</button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {error ? <IntegrationErrorNotice error={error} context="action" /> : null}

      {canManage ? (
        <div className="integration-card-actions">
          <button type="button" className="button-ghost" onClick={handleTest} disabled={pending !== null}>
            {t("settings.app-workspace-settings-email-connection-card.23")}</button>
          <button type="button" className="button-ghost" onClick={() => open("rotate")} disabled={pending !== null}>
            {t("settings.app-workspace-settings-email-connection-card.24")}</button>
          <button type="button" className="button-ghost" onClick={() => open("sender")} disabled={pending !== null}>
            {t("settings.app-workspace-settings-email-connection-card.25")}</button>
        </div>
      ) : null}

      {mode === "rotate" ? (
        <OneTimeCredentialForm
          title={t("settings.app-workspace-settings-email-connection-card.26")}
          credentialLabel={t("settings.app-workspace-settings-email-connection-card.27")}
          submitLabel={t("settings.app-workspace-settings-email-connection-card.28")}
          busyLabel={t("settings.app-workspace-settings-email-connection-card.29")}
          onSubmit={handleRotate}
          onCancel={() => setMode("idle")}
        />
      ) : null}

      {mode === "sender" ? (
        <form
          className="integration-credential-form"
          onSubmit={handleRegisterSender}
          noValidate
          aria-label={t("settings.app-workspace-settings-email-connection-card.30")}
        >
          <h3>{t("settings.app-workspace-settings-email-connection-card.31")}</h3>
          <div className="review-override-grid">
            <label className="filter-field" htmlFor={`${formId}-from`}>
              {t("settings.app-workspace-settings-email-connection-card.32")}<input
                id={`${formId}-from`}
                type="email"
                value={senderDraft.from_address}
                onChange={(event) =>
                  setSenderDraft((current) => ({ ...current, from_address: event.target.value }))
                }
                maxLength={320}
                autoComplete="off"
              />
            </label>
            <label className="filter-field" htmlFor={`${formId}-domain`}>
              {t("settings.app-workspace-settings-email-connection-card.33")}<input
                id={`${formId}-domain`}
                value={senderDraft.domain}
                onChange={(event) =>
                  setSenderDraft((current) => ({ ...current, domain: event.target.value }))
                }
                maxLength={255}
                autoComplete="off"
              />
            </label>
            <label className="filter-field" htmlFor={`${formId}-name`}>
              {t("settings.app-workspace-settings-email-connection-card.34")}<input
                id={`${formId}-name`}
                value={senderDraft.from_name ?? ""}
                onChange={(event) =>
                  setSenderDraft((current) => ({ ...current, from_name: event.target.value }))
                }
                maxLength={120}
                autoComplete="off"
              />
            </label>
            <label className="filter-field" htmlFor={`${formId}-reply`}>
              {t("settings.app-workspace-settings-email-connection-card.35")}<input
                id={`${formId}-reply`}
                type="email"
                value={senderDraft.reply_to ?? ""}
                onChange={(event) =>
                  setSenderDraft((current) => ({ ...current, reply_to: event.target.value }))
                }
                maxLength={320}
                autoComplete="off"
              />
            </label>
          </div>
          {senderValidation ? (
            <p className="field-error" role="alert">
              {senderValidation}
            </p>
          ) : null}
          <div className="filter-actions">
            <button type="submit" className="button-primary" disabled={pending !== null}>
              {t("settings.app-workspace-settings-email-connection-card.36")}</button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              {t("settings.app-workspace-settings-email-connection-card.37")}</button>
          </div>
        </form>
      ) : null}
    </article>
  );
}
