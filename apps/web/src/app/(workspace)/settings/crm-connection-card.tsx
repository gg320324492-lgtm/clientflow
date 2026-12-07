"use client";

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
  const titleId = useId();
  const [mode, setMode] = useState<CardMode>("idle");
  const [pending, setPending] = useState<"test" | "revoke" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [testResult, setTestResult] = useState<HighLevelConnectionTestResponse | null>(null);

  const revoked = connection.status === "revoked";
  const lastTestText = connection.last_tested_at
    ? `${formatIntegrationDateTime(connection.last_tested_at)} · ${HIGHLEVEL_HEALTH_LABELS[connection.health_status]}`
    : "尚未测试";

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
          <h3 id={titleId}>{connection.display_name || "未命名 CRM 连接"}</h3>
          <p className="integration-card-subtitle">
            位置 {connection.location_id} · 认证方式 {connection.auth_mode.toUpperCase()}
          </p>
        </div>
        <ConnectionStatusBadge state={highLevelHealthState(connection)} />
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
          <dt>轮换到期</dt>
          <dd>
            {formatIntegrationDateTime(connection.rotation_due_at)}
            {connection.rotation_overdue && !revoked ? (
              <span className="badge badge-crm-needs_review integration-inline-badge">已逾期</span>
            ) : null}
          </dd>
        </div>
        {connection.previous_credential_active ? (
          <div className="detail-row">
            <dt>旧凭据</dt>
            <dd>
              仍在重叠窗口内，{formatIntegrationDateTime(connection.previous_credential_expires_at)} 失效
            </dd>
          </div>
        ) : null}
        {revoked ? (
          <div className="detail-row">
            <dt>撤销时间</dt>
            <dd>{formatIntegrationDateTime(connection.revoked_at)}，凭据已擦除</dd>
          </div>
        ) : null}
      </dl>

      {testResult ? (
        <p className="integration-test-result" role="status">
          测试结果：{HIGHLEVEL_TEST_STATUS_LABELS[testResult.status]}（
          {formatIntegrationDateTime(testResult.checked_at)}）
          {testResult.latency_ms === null ? "" : ` · ${testResult.latency_ms} 毫秒`}
          {testResult.synthetic ? " · 合成探测，未调用真实供应商" : " · 供应商探测"}
          {testResult.error_code ? ` · 错误码 ${testResult.error_code}` : ""}
        </p>
      ) : null}

      {error ? <IntegrationErrorNotice error={error} context="action" /> : null}

      {canManage && !revoked ? (
        <div className="integration-card-actions">
          <button type="button" className="button-ghost" onClick={handleTest} disabled={pending !== null}>
            测试连接
          </button>
          <button type="button" className="button-ghost" onClick={() => open("rotate")} disabled={pending !== null}>
            轮换令牌
          </button>
          <button type="button" className="button-ghost" onClick={() => open("revoke")} disabled={pending !== null}>
            撤销连接
          </button>
        </div>
      ) : null}
      {canManage && revoked ? (
        <p className="integration-card-note">连接已撤销，凭据已擦除；如需恢复请创建新连接。</p>
      ) : null}

      {mode === "rotate" ? (
        <OneTimeCredentialForm
          title="轮换令牌"
          credentialLabel="新的 API 令牌"
          submitLabel="保存新令牌"
          busyLabel="正在保存…"
          onSubmit={handleRotate}
          onCancel={() => setMode("idle")}
        />
      ) : null}

      {mode === "revoke" ? (
        <div className="integration-confirm" role="group" aria-label="确认撤销连接">
          <p>撤销会擦除已保存的凭据且无法恢复。</p>
          <div className="filter-actions">
            <button type="button" className="button-primary" onClick={handleRevoke} disabled={pending !== null}>
              确认撤销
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
        </div>
      ) : null}
    </article>
  );
}
