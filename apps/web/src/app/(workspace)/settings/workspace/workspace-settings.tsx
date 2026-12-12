"use client";

import type { ApiClient, WorkspaceSettings } from "@clientflow/api-client";
import { useEffect, useState, type FormEvent } from "react";

import { LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { useSession } from "@/components/session-provider";

import { formatIntegrationDateTime } from "../integration-format";

const COMMON_TIMEZONES = [
  "UTC",
  "Europe/Berlin",
  "Europe/London",
  "America/New_York",
  "America/Los_Angeles",
  "Asia/Shanghai",
  "Asia/Singapore",
  "Asia/Tokyo",
];

const STATUS_LABELS: Record<WorkspaceSettings["status"], string> = {
  active: "活跃",
  suspended: "已暂停",
};

interface SettingsState {
  status: "loading" | "loaded" | "error";
  data: WorkspaceSettings | null;
  error: unknown;
}

/**
 * 工作区设置（CF-163，S10a）。
 *
 * 只允许修改 name 与 timezone；slug、status、locale 为只读。写入需要
 * ``workspace:manage``（Owner），服务端仍会独立校验并拒绝额外字段。
 */
export function WorkspaceSettingsView({ client }: { client: ApiClient }) {
  const { permissions } = useSession();
  const canManage = permissions.includes("workspace:manage");

  const [state, setState] = useState<SettingsState>({
    status: "loading",
    data: null,
    error: null,
  });
  const [name, setName] = useState("");
  const [timezone, setTimezone] = useState("");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    client.getWorkspaceSettings().then(
      (data) => {
        if (active) {
          setState({ status: "loaded", data, error: null });
          setName(data.name);
          setTimezone(data.timezone);
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", data: null, error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setNotice(null);
    setSaveError(null);
    try {
      const updated = await client.updateWorkspaceSettings({
        name: name.trim(),
        timezone: timezone.trim(),
      });
      setState({ status: "loaded", data: updated, error: null });
      setName(updated.name);
      setTimezone(updated.timezone);
      setNotice("工作区设置已保存。");
    } catch (error) {
      setSaveError(error);
    } finally {
      setPending(false);
    }
  }

  if (state.status === "loading") {
    return <LoadingState label="正在加载工作区设置…" />;
  }
  if (state.status === "error") {
    return (
      <IntegrationErrorNotice error={state.error} context="load" subject="工作区设置" />
    );
  }

  const data = state.data;
  if (!data) {
    return null;
  }

  return (
    <div className="workspace-settings">
      <section className="detail-card" aria-label="工作区信息">
        <header className="detail-card-header">
          <h2>工作区信息</h2>
        </header>
        <dl className="detail-list">
          <div className="detail-row">
            <dt>工作区 ID</dt>
            <dd>
              <code>{data.slug}</code>
            </dd>
          </div>
          <div className="detail-row">
            <dt>状态</dt>
            <dd>{STATUS_LABELS[data.status]}</dd>
          </div>
          <div className="detail-row">
            <dt>语言区域</dt>
            <dd>{data.locale}</dd>
          </div>
          <div className="detail-row">
            <dt>创建时间</dt>
            <dd>{formatIntegrationDateTime(data.created_at)}</dd>
          </div>
        </dl>
      </section>

      {canManage ? (
        <form className="detail-card workspace-settings-form" onSubmit={handleSubmit}>
          <header className="detail-card-header">
            <h2>可修改设置</h2>
          </header>
          <label className="filter-field" htmlFor="workspace-name">
            工作区名称
            <input
              id="workspace-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={200}
              disabled={pending}
              autoComplete="off"
            />
          </label>
          <label className="filter-field" htmlFor="workspace-timezone">
            时区
            <input
              id="workspace-timezone"
              value={timezone}
              onChange={(event) => setTimezone(event.target.value)}
              maxLength={64}
              list="workspace-timezones"
              disabled={pending}
              autoComplete="off"
            />
          </label>
          <datalist id="workspace-timezones">
            {COMMON_TIMEZONES.map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
          <p className="filter-hint">
            IANA 名称，例如 UTC、Europe/Berlin、Asia/Shanghai。slug 与状态不可在此修改。
          </p>
          <div className="filter-actions">
            <button type="submit" className="button-primary" disabled={pending}>
              {pending ? "正在保存…" : "保存设置"}
            </button>
          </div>
          {notice ? (
            <p className="workspace-settings-notice" role="status">
              {notice}
            </p>
          ) : null}
          {saveError ? (
            <IntegrationErrorNotice error={saveError} context="action" />
          ) : null}
        </form>
      ) : (
        <p className="workspace-settings-readonly">
          当前角色只能查看工作区设置；修改需要 Owner 权限。
        </p>
      )}
    </div>
  );
}
