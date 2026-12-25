"use client";

import { useI18n } from "@/components/i18n-provider";
import { Select } from "@/components/ui/select";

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
import { EnvelopeIcon } from "@/components/empty-state-icons";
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
  const { t } = useI18n();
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
    upsert(created, t("settings.app-workspace-settings-email-connections-section.1"));
    setCreateOpen(false);
  }

  async function handleRotate(connectionId: string, credential: string) {
    const rotated = await client.rotateEmailConnection(connectionId, { credential });
    upsert(rotated, t("settings.app-workspace-settings-email-connections-section.2"));
  }

  async function handleTest(connectionId: string): Promise<EmailConnectionTestResponse> {
    const result = await client.testEmailConnection(connectionId);
    upsert(result.connection, t("settings.app-workspace-settings-email-connections-section.3"));
    return result;
  }

  async function handleRegisterSender(connectionId: string, draft: SenderDraft) {
    const sender = await client.registerEmailSender(connectionId, draft);
    setSendersByConnection((current) => ({
      ...current,
      [connectionId]: upsertById(current[connectionId] ?? [], sender),
    }));
    setNotice(t("settings.app-workspace-settings-email-connections-section.4"));
  }

  async function handleVerifySender(senderId: string) {
    const result = await client.verifyEmailSender(senderId);
    const connectionId = result.sender.connection_id;
    setSendersByConnection((current) => ({
      ...current,
      [connectionId]: upsertById(current[connectionId] ?? [], result.sender),
    }));
    setNotice(result.approved ? t("settings.app-workspace-settings-email-connections-section.5") : t("settings.app-workspace-settings-email-connections-section.6"));
  }

  return (
    <section className="integration-section" aria-labelledby="email-connections-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="email-connections-heading">{t("settings.app-workspace-settings-email-connections-section.7")}</h2>
          <p>
            {t("settings.app-workspace-settings-email-connections-section.8")}</p>
        </div>
        {canManage && state.status === "loaded" && !createOpen ? (
          <button type="button" className="button-primary" onClick={() => setCreateOpen(true)}>
            {t("settings.app-workspace-settings-email-connections-section.9")}</button>
        ) : null}
      </header>

      {notice ? (
        <p className="integration-notice" role="status">
          {notice}
        </p>
      ) : null}

      {createOpen ? (
        <OneTimeCredentialForm
          title={t("settings.app-workspace-settings-email-connections-section.10")}
          credentialLabel={t("settings.app-workspace-settings-email-connections-section.11")}
          submitLabel={t("settings.app-workspace-settings-email-connections-section.12")}
          busyLabel={t("settings.app-workspace-settings-email-connections-section.13")}
          onSubmit={handleCreate}
          onCancel={() => setCreateOpen(false)}
        >
          <div className="review-override-grid">
            <label className="filter-field" htmlFor={`${formId}-provider`}>
              {t("settings.app-workspace-settings-email-connections-section.14")}<Select
                id={`${formId}-provider`}
                value={provider}
                onChange={(value) => setProvider(value as EmailProvider)}
                options={[
                  { value: "sparkpost", label: "SparkPost" },
                  { value: "mailgun", label: "Mailgun" },
                ]}
              />
            </label>
            <label className="filter-field" htmlFor={`${formId}-region`}>
              {t("settings.app-workspace-settings-email-connections-section.15")}<Select
                id={`${formId}-region`}
                value={region}
                onChange={(value) => setRegion(value as EmailRegion)}
                options={[
                  { value: "eu", label: t("settings.app-workspace-settings-email-connections-section.16") },
                  { value: "us", label: t("settings.app-workspace-settings-email-connections-section.17") },
                ]}
              />
            </label>
          </div>
        </OneTimeCredentialForm>
      ) : null}

      {state.status === "loading" ? <LoadingState label={t("settings.app-workspace-settings-email-connections-section.18")} /> : null}
      {state.status === "error" ? <IntegrationLoadError error={state.error} onRetry={reload} /> : null}
      {state.status === "loaded" && state.items.length === 0 ? (
        <EmptyState
          title={t("settings.app-workspace-settings-email-connections-section.19")}
          description={t("settings.app-workspace-settings-email-connections-section.20")}
          icon={<EnvelopeIcon />}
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
            {t("settings.app-workspace-settings-email-connections-section.21")}</p>
        </>
      ) : null}
    </section>
  );
}
