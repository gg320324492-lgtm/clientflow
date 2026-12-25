"use client";

import { useI18n } from "@/components/i18n-provider";
import { Checkbox } from "@/components/ui/checkbox";
import { tr } from "@/lib/i18n/translate";

import type {
  ApiClient,
  BusinessHours,
  BusinessHoursDay,
  WorkspaceSettings,
} from "@clientflow/api-client";
import { useEffect, useState, type FormEvent } from "react";

import { LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { PendingButton } from "@/components/pending-button";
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
  get active() {
    return tr("settingsAdmin.app-workspace-settings-workspace-workspace-settings.1");
  },
  get suspended() {
    return tr("settingsAdmin.app-workspace-settings-workspace-workspace-settings.2");
  },
};

/** 工作区语言的可读标签（CF-209）：按当前界面语言本地化，未知代码原样展示。 */
function localeDisplayLabel(locale: string): string {
  switch (locale) {
    case "zh-CN":
      return tr("settingsAdmin.locale.zh-CN");
    case "en":
    case "en-US":
      return tr("settingsAdmin.locale.en");
    default:
      return locale;
  }
}

const DEFAULT_OPEN = "09:00";
const DEFAULT_CLOSE = "18:00";

/* 星期顺序与 i18n key（CF-211）：标签在组件内按当前语言求值，避免语言切换后不更新。 */
const BUSINESS_DAY_KEYS: readonly { key: string; labelKey: string }[] = [
  { key: "monday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.3" },
  { key: "tuesday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.4" },
  { key: "wednesday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.5" },
  { key: "thursday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.6" },
  { key: "friday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.7" },
  { key: "saturday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.8" },
  { key: "sunday", labelKey: "settingsAdmin.app-workspace-settings-workspace-workspace-settings.9" },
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
    BUSINESS_DAY_KEYS.map(({ key }) => [key, { closed: false, open: DEFAULT_OPEN, close: DEFAULT_CLOSE }]),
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
  for (const { key } of BUSINESS_DAY_KEYS) {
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
    BUSINESS_DAY_KEYS.map(({ key }) => {
      // BUSINESS_DAY_KEYS 常量保证七键齐全，索引访问必然命中。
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
  const { t } = useI18n();
  const { permissions } = useSession();
  const canManage = permissions.includes("workspace:manage");
  // 星期标签随语言切换即时更新（CF-211）。
  const businessDays = BUSINESS_DAY_KEYS.map(({ key, labelKey }) => ({
    key,
    label: t(labelKey),
  }));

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
      // day 来自 BUSINESS_DAY_KEYS 常量，键必然存在。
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
      setNotice(t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.10"));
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
      setNotice(t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.11"));
    } catch (error) {
      setSaveError(error);
    } finally {
      setPending(false);
    }
  }

  if (state.status === "loading") {
    return <LoadingState label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.12")} />;
  }
  if (state.status === "error") {
    return (
      <IntegrationErrorNotice error={state.error} context="load" subject={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.13")} />
    );
  }

  const data = state.data;
  if (!data) {
    return null;
  }

  function formatDay(entry: BusinessHoursDay | null): string {
    return entry ? `${entry.open} – ${entry.close}` : t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.14");
  }

  return (
    <div className="workspace-settings">
      <section className="detail-card" aria-label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.15")}>
        <header className="detail-card-header">
          <h2>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.16")}</h2>
        </header>
        <dl className="detail-list">
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.17")}</dt>
            <dd>
              <code>{data.slug}</code>
            </dd>
          </div>
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.18")}</dt>
            <dd>{STATUS_LABELS[data.status]}</dd>
          </div>
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.19")}</dt>
            <dd>{localeDisplayLabel(data.locale)}</dd>
          </div>
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.20")}</dt>
            <dd>{formatIntegrationDateTime(data.created_at)}</dd>
          </div>
        </dl>
      </section>

      {canManage ? (
        <form className="detail-card workspace-settings-form" onSubmit={handleSubmit}>
          <header className="detail-card-header">
            <h2>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.21")}</h2>
          </header>
          <label className="filter-field" htmlFor="workspace-name">
            {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.22")}<input
              id="workspace-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={200}
              disabled={pending}
              autoComplete="off"
            />
          </label>
          <label className="filter-field" htmlFor="workspace-timezone">
            {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.23")}<input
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
            {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.24")}</p>

          <fieldset className="business-hours-editor" aria-label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.25")}>
            <legend>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.26")}</legend>
            {businessDays.map(({ key, label }) => {
              // key 来自 BUSINESS_DAY_KEYS 常量，键必然存在。
              const draft = businessHoursDrafts[key] as BusinessHoursDraft;
              return (
                <div className="business-hours-row" key={key}>
                  <span className="business-hours-day">{label}</span>
                  <label className="business-hours-closed">
                    <Checkbox
                      aria-label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.27", { v0: label })}
                      checked={draft.closed}
                      onChange={(event) =>
                        updateDraft(key, { closed: event.target.checked })
                      }
                      disabled={pending}
                    />
                    {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.28")}</label>
                  <label className="business-hours-time" htmlFor={`business-${key}-open`}>
                    {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.29")}<input
                      id={`business-${key}-open`}
                      type="time"
                      value={draft.open}
                      onChange={(event) => updateDraft(key, { open: event.target.value })}
                      disabled={pending || draft.closed}
                      aria-label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.30", { v0: label })}
                    />
                  </label>
                  <label className="business-hours-time" htmlFor={`business-${key}-close`}>
                    {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.31")}<input
                      id={`business-${key}-close`}
                      type="time"
                      value={draft.close}
                      onChange={(event) => updateDraft(key, { close: event.target.value })}
                      disabled={pending || draft.closed}
                      aria-label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.32", { v0: label })}
                    />
                  </label>
                </div>
              );
            })}
            <p className="filter-hint">
              {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.33")}</p>
          </fieldset>

          <div className="filter-actions">
            <PendingButton
              type="submit"
              pending={pending}
              pendingLabel={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.34")}
            >
              {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.35")}
            </PendingButton>
            <button
              type="button"
              className="button-ghost"
              onClick={handleClearBusinessHours}
              disabled={pending}
            >
              {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.36")}</button>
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
        <section className="detail-card" aria-label={t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.37")}>
          <header className="detail-card-header">
            <h2>{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.38")}</h2>
          </header>
          {data.business_hours ? (
            <dl className="detail-list">
              {businessDays.map(({ key, label }) => {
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
            <p className="workspace-settings-readonly">{t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.39")}</p>
          )}
          <p className="workspace-settings-readonly">
            {t("settingsAdmin.app-workspace-settings-workspace-workspace-settings.40")}</p>
        </section>
      )}
    </div>
  );
}
