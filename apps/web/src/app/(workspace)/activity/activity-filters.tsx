"use client";

import { useI18n } from "@/components/i18n-provider";

import { useId, useState, type FormEvent } from "react";

import {
  RUN_SOURCES,
  RUN_STATES,
  runSourceLabel,
  runStateLabel,
  type ActivityFilters,
} from "@/lib/activity";

interface FormValues {
  state: string;
  source: string;
  errorCode: string;
  startedAfter: string;
  startedBefore: string;
}

function formFromFilters(filters: ActivityFilters): FormValues {
  return {
    state: filters.state,
    source: filters.source,
    errorCode: filters.errorCode,
    startedAfter: filters.startedAfter,
    startedBefore: filters.startedBefore,
  };
}

export interface ActivityFilterBarProps {
  filters: ActivityFilters;
  onApply: (filters: ActivityFilters) => void;
  onClear: () => void;
}

/**
 * 活动列表筛选栏（CF-076）。
 *
 * 只提供后端 allowlist 支持的维度；提交后由调用方写入 URL，任何筛选变化
 * 都从第一页重新请求。日期按 `datetime-local` 输入，提交时转成 UTC ISO。
 */
export function ActivityFilterBar({
  filters,
  onApply,
  onClear,
}: ActivityFilterBarProps) {
  const { t } = useI18n();
  const errorCodeListId = useId();
  // 调用方以筛选键作为 key：URL 变化时表单重新挂载，天然重置。
  const [values, setValues] = useState<FormValues>(() => formFromFilters(filters));

  function update(key: keyof FormValues, value: string) {
    setValues((current) => ({ ...current, [key]: value }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onApply({
      state: values.state,
      source:
        values.source === "event" || values.source === "manual"
          ? values.source
          : "",
      errorCode: values.errorCode.trim(),
      startedAfter: values.startedAfter,
      startedBefore: values.startedBefore,
    });
  }

  return (
    <form className="lead-filter-form" role="search" onSubmit={handleSubmit}>
      <div className="filter-grid filter-grid-activity">
        <label className="filter-field">
          <span>{t("activity.app-workspace-activity-activity-filters.1")}</span>
          <select
            name="state"
            value={values.state}
            onChange={(event) => update("state", event.target.value)}
          >
            <option value="">{t("activity.app-workspace-activity-activity-filters.2")}</option>
            {RUN_STATES.map((state) => (
              <option key={state} value={state}>
                {runStateLabel(state)}
              </option>
            ))}
          </select>
        </label>

        <label className="filter-field">
          <span>{t("activity.app-workspace-activity-activity-filters.3")}</span>
          <select
            name="source"
            value={values.source}
            onChange={(event) => update("source", event.target.value)}
          >
            <option value="">{t("activity.app-workspace-activity-activity-filters.4")}</option>
            {RUN_SOURCES.map((source) => (
              <option key={source} value={source}>
                {runSourceLabel(source)}
              </option>
            ))}
          </select>
        </label>

        <label className="filter-field">
          <span>{t("activity.app-workspace-activity-activity-filters.5")}</span>
          <input
            name="error_code"
            type="text"
            list={errorCodeListId}
            autoComplete="off"
            placeholder={t("activity.app-workspace-activity-activity-filters.6")}
            value={values.errorCode}
            onChange={(event) => update("errorCode", event.target.value)}
          />
          <datalist id={errorCodeListId}>
            {["provider_timeout", "rate_limited", "webhook_rate_limited", "transport_disabled", "verification_disabled"].map(
              (code) => (
                <option key={code} value={code} />
              ),
            )}
          </datalist>
        </label>

        {/* CF-211：开始时间收成一个区间对，与线索页「创建时间」分组一致。 */}
        <div
          className="filter-field filter-field-daterange"
          role="group"
          aria-label={t("activity.app-workspace-activity-activity-filters.12")}
        >
          <span className="filter-daterange-label">
            {t("activity.app-workspace-activity-activity-filters.12")}
          </span>
          <div className="filter-daterange-inputs">
            <label>
              <span>{t("activity.app-workspace-activity-activity-filters.7")}</span>
              <input
                name="started_after"
                type="datetime-local"
                value={values.startedAfter}
                onChange={(event) => update("startedAfter", event.target.value)}
              />
            </label>
            <label>
              <span>{t("activity.app-workspace-activity-activity-filters.8")}</span>
              <input
                name="started_before"
                type="datetime-local"
                value={values.startedBefore}
                onChange={(event) => update("startedBefore", event.target.value)}
              />
            </label>
          </div>
        </div>
      </div>

      <p className="filter-hint">
        {t("activity.app-workspace-activity-activity-filters.9")}</p>

      <div className="filter-actions">
        <button type="submit" className="button-primary">
          {t("activity.app-workspace-activity-activity-filters.10")}</button>
        <button type="button" className="button-ghost" onClick={onClear}>
          {t("activity.app-workspace-activity-activity-filters.11")}</button>
      </div>
    </form>
  );
}
