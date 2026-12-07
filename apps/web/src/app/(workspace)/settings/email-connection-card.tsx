"use client";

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
    : "尚未测试";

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
      setSenderValidation("请输入发件地址。");
      return;
    }
    if (!senderDraft.domain.trim()) {
      setSenderValidation("请输入域名。");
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
            凭据指纹 <code>{connection.credential_fingerprint}</code>
          </p>
        </div>
        <ConnectionStatusBadge state={emailHealthState(connection)} />
      </header>

      <dl className="detail-list">
        <div className="detail-row">
          <dt>最近测试</dt>
          <dd>{lastTestText}</dd>
        </div>
        {connection.last_test_error_code ? (
          <div className="detail-row">
            <dt>最近错误码</dt>
            <dd>
              <code>{connection.last_test_error_code}</code>
            </dd>
          </div>
        ) : null}
        <div className="detail-row">
          <dt>发件人</dt>
          <dd>{senders.length > 0 ? `${senders.length} 个（本次会话登记）` : "本次会话尚未登记"}</dd>
        </div>
      </dl>

      {testResult ? (
        <p className="integration-test-result" role="status">
          测试结果：{testResult.reachable ? "可达" : "不可达"}（
          {formatIntegrationDateTime(testResult.checked_at)}）
          {testResult.latency_ms === null ? "" : ` · ${testResult.latency_ms} 毫秒`}
          {testResult.synthetic ? " · 合成探测，未调用真实供应商" : " · 供应商探测"}
          {testResult.error_code ? ` · 错误码 ${testResult.error_code}` : ""}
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
                  <span className="badge badge-health-verified" title="连接与发件人均已通过验证">
                    发送就绪
                  </span>
                ) : null}
                <p className="integration-sender-meta">
                  域名 {sender.domain}
                  {sender.from_name ? ` · ${sender.from_name}` : ""}
                  {sender.reply_to ? ` · 回复至 ${sender.reply_to}` : ""}
                </p>
                {sender.last_verification_error_code ? (
                  <p className="integration-sender-meta">
                    最近验证错误码：<code>{sender.last_verification_error_code}</code>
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
                  验证发件人
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {error ? <IntegrationErrorNotice error={error} context="action" /> : null}

      {canManage ? (
        <div className="integration-card-actions">
          <button type="button" className="button-ghost" onClick={handleTest} disabled={pending !== null}>
            测试连接
          </button>
          <button type="button" className="button-ghost" onClick={() => open("rotate")} disabled={pending !== null}>
            轮换凭据
          </button>
          <button type="button" className="button-ghost" onClick={() => open("sender")} disabled={pending !== null}>
            登记发件人
          </button>
        </div>
      ) : null}

      {mode === "rotate" ? (
        <OneTimeCredentialForm
          title="轮换凭据"
          credentialLabel="新的供应商凭据"
          submitLabel="保存新凭据"
          busyLabel="正在保存…"
          onSubmit={handleRotate}
          onCancel={() => setMode("idle")}
        />
      ) : null}

      {mode === "sender" ? (
        <form
          className="integration-credential-form"
          onSubmit={handleRegisterSender}
          noValidate
          aria-label="登记发件人身份"
        >
          <h3>登记发件人身份</h3>
          <div className="review-override-grid">
            <label className="filter-field" htmlFor={`${formId}-from`}>
              发件地址
              <input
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
              域名
              <input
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
              显示名称（可选）
              <input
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
              回复地址（可选）
              <input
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
              保存发件人
            </button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              取消
            </button>
          </div>
        </form>
      ) : null}
    </article>
  );
}
