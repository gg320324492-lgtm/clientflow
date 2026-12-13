"use client";

import type {
  ApiClient,
  BusinessHours,
  BusinessHoursDay,
  WorkspaceSettings,
} from "@clientflow/api-client";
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

const DEFAULT_OPEN = "09:00";
const DEFAULT_CLOSE = "18:00";

const BUSINESS_DAYS: readonly { key: string; label: string }[] = [
  { key: "monday", label: "周一" },
  { key: "tuesday", label: "周二" },
  { key: "wednesday", label: "周三" },
  { key: "thursday", label: "周四" },
  { key: "friday", label: "周五" },
  { key: "saturday", label: "周六" },
  { key: "sunday", label: "周日" },
];

/** 编辑态的一行：休息（closed）或 open/close 时间。 */
interface BusinessHoursDraft {
  closed: boolean;
  open: string;
  close: string;
}

type BusinessHoursDrafts = Record<string, BusinessHoursDraft>;

function defaultDrafts(): BusinessHoursDrafts {
  return Object.fromEntries(
    BUSINESS_DAYS.map(({ key }) => [key, { closed: false, open: DEFAULT_OPEN, close: DEFAULT_CLOSE }]),
  );
}

/** 从已保存的营业时间还原编辑态；未配置时用默认工作日草稿。 */
function draftsFromBusinessHours(hours: BusinessHours | null): BusinessHoursDrafts {
  const drafts = defaultDrafts();
  if (!hours) {
    // 未配置时给出常见默认（工作日 09:00–18:00，周末休息）。
    drafts.saturday = { closed: true, open: DEFAULT_OPEN, close: DEFAULT_CLOSE };
    drafts.sunday = { closed: true, open: DEFAULT_OPEN, close: DEFAULT_CLOSE };
    return drafts;
  }
  for (const { key } of BUSINESS_DAYS) {
    const entry: BusinessHoursDay | null | undefined = hours[key];
    if (entry === null || entry === undefined) {
      drafts[key] = { closed: true, open: DEFAULT_OPEN, close: DEFAULT_CLOSE };
    } else {
      drafts[key] = {
        closed: false,
        open: entry.open,
        close: entry.close,
      };
    }
  }
  return drafts;
}

/** 编辑态 → 七键请求体（保存时组装；全部休息也发送对象）。 */
function businessHoursFromDrafts(drafts: BusinessHoursDrafts): BusinessHours {
  return Object.fromEntries(
    BUSINESS_DAYS.map(({ key }) => {
      // BUSINESS_DAYS 常量保证七键齐全，索引访问必然命中。
      const draft = drafts[key] as BusinessHoursDraft;
      return [
        key,
        draft.closed ? null : { open: draft.open, close: draft.close },
      ];
    }),
  );
}

interface SettingsState {
  status: "loading" | "loaded" | "error";
  data: WorkspaceSettings | null;
  error: unknown;
}

/**
 * 工作区设置（CF-163/CF-168，S10a）。
 *
 * 允许修改 name、timezone 与七天营业时间；slug、status、locale 为只读。
 * 写入需要 ``workspace:manage``（Owner），服务端仍会独立校验并拒绝额外字段。
 * 营业时间目前只持久化与展示，暂未接入时间窗/跟进策略。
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
  const [businessHoursDrafts, setBusinessHoursDrafts] =
    useState<BusinessHoursDrafts>(defaultDrafts);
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
          setBusinessHoursDrafts(draftsFromBusinessHours(data.business_hours));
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

  function updateDraft(
    day: string,
    patch: Partial<BusinessHoursDraft>,
  ) {
    setBusinessHoursDrafts((current) => {
      // day 来自 BUSINESS_DAYS 常量，键必然存在。
      const draft = current[day] as BusinessHoursDraft;
      return {
        ...current,
        [day]: { ...draft, ...patch },
      };
    });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setNotice(null);
    setSaveError(null);
    try {
      const updated = await client.updateWorkspaceSettings({
        name: name.trim(),
        timezone: timezone.trim(),
        business_hours: businessHoursFromDrafts(businessHoursDrafts),
      });
      setState({ status: "loaded", data: updated, error: null });
      setName(updated.name);
      setTimezone(updated.timezone);
      setBusinessHoursDrafts(draftsFromBusinessHours(updated.business_hours));
      setNotice("工作区设置已保存。");
    } catch (error) {
      setSaveError(error);
    } finally {
      setPending(false);
    }
  }

  async function handleClearBusinessHours() {
    setPending(true);
    setNotice(null);
    setSaveError(null);
    try {
      const updated = await client.updateWorkspaceSettings({
        business_hours: null,
      });
      setState({ status: "loaded", data: updated, error: null });
      setBusinessHoursDrafts(draftsFromBusinessHours(null));
      setNotice("营业时间已清除。");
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

  function formatDay(entry: BusinessHoursDay | null): string {
    return entry ? `${entry.open} – ${entry.close}` : "休息";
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

          <fieldset className="business-hours-editor" aria-label="营业时间">
            <legend>营业时间</legend>
            {BUSINESS_DAYS.map(({ key, label }) => {
              // key 来自 BUSINESS_DAYS 常量，键必然存在。
              const draft = businessHoursDrafts[key] as BusinessHoursDraft;
              return (
                <div className="business-hours-row" key={key}>
                  <span className="business-hours-day">{label}</span>
                  <label className="business-hours-closed">
                    <input
                      type="checkbox"
                      aria-label={`${label}休息`}
                      checked={draft.closed}
                      onChange={(event) =>
                        updateDraft(key, { closed: event.target.checked })
                      }
                      disabled={pending}
                    />
                    休息
                  </label>
                  <label className="business-hours-time" htmlFor={`business-${key}-open`}>
                    开
                    <input
                      id={`business-${key}-open`}
                      type="time"
                      value={draft.open}
                      onChange={(event) => updateDraft(key, { open: event.target.value })}
                      disabled={pending || draft.closed}
                      aria-label={`${label}开始时间`}
                    />
                  </label>
                  <label className="business-hours-time" htmlFor={`business-${key}-close`}>
                    关
                    <input
                      id={`business-${key}-close`}
                      type="time"
                      value={draft.close}
                      onChange={(event) => updateDraft(key, { close: event.target.value })}
                      disabled={pending || draft.closed}
                      aria-label={`${label}结束时间`}
                    />
                  </label>
                </div>
              );
            })}
            <p className="filter-hint">
              24 小时制，开始时间须早于结束时间；不支持跨午夜。目前营业时间仅在此保存与展示，
              暂未接入时间窗与跟进策略。
            </p>
          </fieldset>

          <div className="filter-actions">
            <button type="submit" className="button-primary" disabled={pending}>
              {pending ? "正在保存…" : "保存设置"}
            </button>
            <button
              type="button"
              className="button-ghost"
              onClick={handleClearBusinessHours}
              disabled={pending}
            >
              清除营业时间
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
        <section className="detail-card" aria-label="营业时间">
          <header className="detail-card-header">
            <h2>营业时间</h2>
          </header>
          {data.business_hours ? (
            <dl className="detail-list">
              {BUSINESS_DAYS.map(({ key, label }) => {
                const saved = data.business_hours as BusinessHours;
                return (
                  <div className="detail-row" key={key}>
                    <dt>{label}</dt>
                    <dd>{formatDay(saved[key] ?? null)}</dd>
                  </div>
                );
              })}
            </dl>
          ) : (
            <p className="workspace-settings-readonly">未配置营业时间。</p>
          )}
          <p className="workspace-settings-readonly">
            当前角色只能查看工作区设置；修改需要 Owner 权限。
          </p>
        </section>
      )}
    </div>
  );
}
