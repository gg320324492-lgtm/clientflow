"use client";

import { useState, type FormEvent } from "react";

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
      <div className="filter-grid">
        <label className="filter-field">
          <span>运行状态</span>
          <select
            name="state"
            value={values.state}
            onChange={(event) => update("state", event.target.value)}
          >
            <option value="">全部状态</option>
            {RUN_STATES.map((state) => (
              <option key={state} value={state}>
                {runStateLabel(state)}
              </option>
            ))}
          </select>
        </label>

        <label className="filter-field">
          <span>来源</span>
          <select
            name="source"
            value={values.source}
            onChange={(event) => update("source", event.target.value)}
          >
            <option value="">全部来源</option>
            {RUN_SOURCES.map((source) => (
              <option key={source} value={source}>
                {runSourceLabel(source)}
              </option>
            ))}
          </select>
        </label>

        <label className="filter-field">
          <span>错误码</span>
          <input
            name="error_code"
            type="text"
            placeholder="例如 provider_timeout"
            value={values.errorCode}
            onChange={(event) => update("errorCode", event.target.value)}
          />
        </label>

        <label className="filter-field">
          <span>开始时间不早于</span>
          <input
            name="started_after"
            type="datetime-local"
            value={values.startedAfter}
            onChange={(event) => update("startedAfter", event.target.value)}
          />
        </label>

        <label className="filter-field">
          <span>开始时间不晚于</span>
          <input
            name="started_before"
            type="datetime-local"
            value={values.startedBefore}
            onChange={(event) => update("startedBefore", event.target.value)}
          />
        </label>
      </div>

      <p className="filter-hint">
        日期按当前浏览器时区解释，并在请求时转换为 UTC；游标分页由服务端提供。
      </p>

      <div className="filter-actions">
        <button type="submit" className="button-primary">
          应用筛选
        </button>
        <button type="button" className="button-ghost" onClick={onClear}>
          清除筛选
        </button>
      </div>
    </form>
  );
}
