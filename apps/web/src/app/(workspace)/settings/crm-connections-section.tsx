"use client";

import type {
  ApiClient,
  HighLevelConnection,
  HighLevelConnectionTestResponse,
} from "@clientflow/api-client";
import { useEffect, useId, useState } from "react";

import { EmptyState, LoadingState } from "@/components/async-state";
import { IntegrationLoadError } from "@/components/integration-error-notice";
import { OneTimeCredentialForm } from "@/components/one-time-credential-form";

import { CrmConnectionCard } from "./crm-connection-card";
import { upsertById } from "./integration-format";

type ListStatus = "loading" | "loaded" | "error";

interface ListState {
  status: ListStatus;
  items: HighLevelConnection[];
  error: unknown;
}

const INITIAL_STATE: ListState = { status: "loading", items: [], error: null };

export interface CrmConnectionsSectionProps {
  client: ApiClient;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
}

/**
 * CRM 连接区块（CF-077）：列表、创建、轮换、撤销、测试。
 *
 * 读模型来自后端，不含令牌。创建与轮换通过一次性凭据表单完成：凭据在提交
 * 瞬间交给请求体，表单状态立即清空，页面任何位置都不再出现凭据。
 */
export function CrmConnectionsSection({ client, canManage }: CrmConnectionsSectionProps) {
  const formId = useId();
  const [state, setState] = useState<ListState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [locationId, setLocationId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    client.listHighLevelConnections().then(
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

  function upsert(connection: HighLevelConnection, message: string) {
    setState((current) => ({
      status: "loaded",
      items: upsertById(current.items, connection),
      error: null,
    }));
    setNotice(message);
  }

  async function handleCreate(token: string) {
    const created = await client.createHighLevelConnection({
      location_id: locationId.trim(),
      display_name: displayName.trim(),
      token,
    });
    upsert(created, "CRM 连接已创建。凭据已加密保存，不会再次显示。");
    setCreateOpen(false);
    setLocationId("");
    setDisplayName("");
  }

  async function handleRotate(connectionId: string, token: string) {
    const rotated = await client.rotateHighLevelConnection(connectionId, { token });
    upsert(rotated, "令牌已轮换。新令牌已加密保存，不会再次显示。");
  }

  async function handleRevoke(connectionId: string) {
    const result = await client.revokeHighLevelConnection(connectionId);
    upsert(
      result.connection,
      result.already_revoked ? "连接此前已撤销。" : "连接已撤销，已保存的凭据已擦除。",
    );
  }

  async function handleTest(connectionId: string): Promise<HighLevelConnectionTestResponse> {
    const result = await client.testHighLevelConnection(connectionId);
    upsert(result.connection, "连接测试已完成。");
    return result;
  }

  return (
    <section className="integration-section" aria-labelledby="crm-connections-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="crm-connections-heading">CRM 连接</h2>
          <p>
            GoHighLevel 位置连接。连接测试使用后端内置的合成探测，不会调用真实供应商。
          </p>
        </div>
        {canManage && state.status === "loaded" && !createOpen ? (
          <button type="button" className="button-primary" onClick={() => setCreateOpen(true)}>
            创建 CRM 连接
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
          title="创建 CRM 连接"
          credentialLabel="API 令牌"
          submitLabel="保存连接"
          busyLabel="正在保存…"
          validate={() => (locationId.trim() ? null : "请输入位置 ID。")}
          onSubmit={handleCreate}
          onCancel={() => setCreateOpen(false)}
        >
          <div className="review-override-grid">
            <label className="filter-field" htmlFor={`${formId}-location`}>
              位置 ID
              <input
                id={`${formId}-location`}
                value={locationId}
                onChange={(event) => setLocationId(event.target.value)}
                maxLength={64}
                autoComplete="off"
              />
            </label>
            <label className="filter-field" htmlFor={`${formId}-display-name`}>
              显示名称（可选）
              <input
                id={`${formId}-display-name`}
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                maxLength={120}
                autoComplete="off"
              />
            </label>
          </div>
        </OneTimeCredentialForm>
      ) : null}

      {state.status === "loading" ? <LoadingState label="正在加载 CRM 连接…" /> : null}
      {state.status === "error" ? <IntegrationLoadError error={state.error} onRetry={reload} /> : null}
      {state.status === "loaded" && state.items.length === 0 ? (
        <EmptyState
          title="还没有 CRM 连接"
          description="创建连接后，这里会显示连接的健康状态与轮换到期时间。"
        />
      ) : null}
      {state.status === "loaded" && state.items.length > 0 ? (
        <div className="integration-card-list">
          {state.items.map((connection) => (
            <CrmConnectionCard
              key={connection.id}
              connection={connection}
              canManage={canManage}
              onRotate={handleRotate}
              onRevoke={handleRevoke}
              onTest={handleTest}
            />
          ))}
        </div>
      ) : null}
    </section>
  );
}
