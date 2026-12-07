"use client";

import type {
  ApiClient,
  EmailConnection,
  EmailConnectionTestResponse,
  EmailProvider,
  EmailRegion,
  EmailSender,
} from "@clientflow/api-client";
import { useEffect, useId, useState } from "react";

import { EmptyState, LoadingState } from "@/components/async-state";
import { IntegrationLoadError } from "@/components/integration-error-notice";
import { OneTimeCredentialForm } from "@/components/one-time-credential-form";

import { EmailConnectionCard, type SenderDraft } from "./email-connection-card";
import { upsertById } from "./integration-format";

type ListStatus = "loading" | "loaded" | "error";

interface ListState {
  status: ListStatus;
  items: EmailConnection[];
  error: unknown;
}

const INITIAL_STATE: ListState = { status: "loading", items: [], error: null };

export interface EmailConnectionsSectionProps {
  client: ApiClient;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
}

/**
 * 邮件连接与发件人区块（CF-077）：列表、创建、轮换、测试、登记与验证发件人。
 *
 * 后端读模型只返回凭据指纹；创建与轮换用一次性凭据表单，提交后立即清空。
 * 后端目前没有发件人列表查询接口，因此发件人只在本次会话内保留。
 */
export function EmailConnectionsSection({ client, canManage }: EmailConnectionsSectionProps) {
  const formId = useId();
  const [state, setState] = useState<ListState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [provider, setProvider] = useState<EmailProvider>("sparkpost");
  const [region, setRegion] = useState<EmailRegion>("eu");
  const [sendersByConnection, setSendersByConnection] = useState<Record<string, EmailSender[]>>({});
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    client.listEmailConnections().then(
      (response) => {
        if (active) {
          setState({ status: "loaded", items: response.items, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", items: [], error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, reloadToken]);

  function reload() {
    setState((current) => ({ ...current, status: "loading", error: null }));
    setReloadToken((token) => token + 1);
  }

  function upsert(connection: EmailConnection, message: string) {
    setState((current) => ({
      status: "loaded",
      items: upsertById(current.items, connection),
      error: null,
    }));
    setNotice(message);
  }

  async function handleCreate(credential: string) {
    const created = await client.createEmailConnection({ provider, region, credential });
    upsert(created, "邮件连接已创建。凭据已加密保存，不会再次显示。");
    setCreateOpen(false);
  }

  async function handleRotate(connectionId: string, credential: string) {
    const rotated = await client.rotateEmailConnection(connectionId, { credential });
    upsert(rotated, "凭据已轮换，连接回到未验证状态。");
  }

  async function handleTest(connectionId: string): Promise<EmailConnectionTestResponse> {
    const result = await client.testEmailConnection(connectionId);
    upsert(result.connection, "连接测试已完成。");
    return result;
  }

  async function handleRegisterSender(connectionId: string, draft: SenderDraft) {
    const sender = await client.registerEmailSender(connectionId, draft);
    setSendersByConnection((current) => ({
      ...current,
      [connectionId]: upsertById(current[connectionId] ?? [], sender),
    }));
    setNotice("发件人已登记，状态为未验证。");
  }

  async function handleVerifySender(senderId: string) {
    const result = await client.verifyEmailSender(senderId);
    const connectionId = result.sender.connection_id;
    setSendersByConnection((current) => ({
      ...current,
      [connectionId]: upsertById(current[connectionId] ?? [], result.sender),
    }));
    setNotice(result.approved ? "发件人已通过验证。" : "发件人未通过验证。");
  }

  return (
    <section className="integration-section" aria-labelledby="email-connections-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="email-connections-heading">邮件连接与发件人</h2>
          <p>
            供应商连接与发件人身份。验证通过只表示身份可用；本页没有任何发送入口，实际发送由后端发送闸门决定。
          </p>
        </div>
        {canManage && state.status === "loaded" && !createOpen ? (
          <button type="button" className="button-primary" onClick={() => setCreateOpen(true)}>
            创建邮件连接
          </button>
        ) : null}
      </header>

      {notice ? (
        <p className="integration-notice" role="status">
          {notice}
        </p>
      ) : null}

      {createOpen ? (
        <OneTimeCredentialForm
          title="创建邮件连接"
          credentialLabel="供应商凭据"
          submitLabel="保存连接"
          busyLabel="正在保存…"
          onSubmit={handleCreate}
          onCancel={() => setCreateOpen(false)}
        >
          <div className="review-override-grid">
            <label className="filter-field" htmlFor={`${formId}-provider`}>
              供应商
              <select
                id={`${formId}-provider`}
                value={provider}
                onChange={(event) => setProvider(event.target.value as EmailProvider)}
              >
                <option value="sparkpost">SparkPost</option>
                <option value="mailgun">Mailgun</option>
              </select>
            </label>
            <label className="filter-field" htmlFor={`${formId}-region`}>
              区域
              <select
                id={`${formId}-region`}
                value={region}
                onChange={(event) => setRegion(event.target.value as EmailRegion)}
              >
                <option value="eu">欧盟</option>
                <option value="us">美国</option>
              </select>
            </label>
          </div>
        </OneTimeCredentialForm>
      ) : null}

      {state.status === "loading" ? <LoadingState label="正在加载邮件连接…" /> : null}
      {state.status === "error" ? <IntegrationLoadError error={state.error} onRetry={reload} /> : null}
      {state.status === "loaded" && state.items.length === 0 ? (
        <EmptyState
          title="还没有邮件连接"
          description="创建连接后，这里会显示连接状态、凭据指纹与发件人身份。"
        />
      ) : null}
      {state.status === "loaded" && state.items.length > 0 ? (
        <>
          <div className="integration-card-list">
            {state.items.map((connection) => (
              <EmailConnectionCard
                key={connection.id}
                connection={connection}
                senders={sendersByConnection[connection.id] ?? []}
                canManage={canManage}
                onRotate={handleRotate}
                onTest={handleTest}
                onRegisterSender={handleRegisterSender}
                onVerifySender={handleVerifySender}
              />
            ))}
          </div>
          <p className="integration-section-note">
            后端尚未提供发件人列表查询接口，这里只显示本次会话中登记的发件人。
          </p>
        </>
      ) : null}
    </section>
  );
}
