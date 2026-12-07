"use client";

import { useState, type FormEvent } from "react";

import {
  INBOX_FILTER_KEYS,
  QUALIFICATION_LABELS,
  QUALIFICATION_STATES,
  parseLeadInboxFilters,
  type InboxFilterKey,
  type LeadInboxFilters,
} from "@/lib/leads-inbox";

type FormValues = Record<InboxFilterKey, string>;

const EMPTY_FORM: FormValues = {
  q: "",
  source: "",
  qualification_state: "",
  assigned_to: "",
  lifecycle_state: "",
  created_after: "",
  created_before: "",
};

function formFromFilters(filters: LeadInboxFilters): FormValues {
  return {
    q: filters.q ?? "",
    source: filters.source ?? "",
    qualification_state: filters.qualification_state ?? "",
    assigned_to: filters.assigned_to ?? "",
    lifecycle_state: filters.lifecycle_state ?? "",
    created_after: filters.created_after ?? "",
    created_before: filters.created_before ?? "",
  };
}

export interface LeadsFilterBarProps {
  filters: LeadInboxFilters;
  onApply: (filters: LeadInboxFilters) => void;
  onClear: () => void;
}

/**
 * 收件箱筛选栏。
 *
 * 资格状态与生命周期状态是两个独立维度，各有自己的字段，绝不合并成一个
 * 「状态」筛选器。提交后由调用方写入 URL，界面状态因此可分享、可后退。
 */
export function LeadsFilterBar({ filters, onApply, onClear }: LeadsFilterBarProps) {
  // 调用方用 filtersKey 作为 key：URL 变化时表单重新挂载，天然重置为
  // 新筛选值，无需在 effect 中同步状态。
  const [values, setValues] = useState<FormValues>(() => formFromFilters(filters));

  function update(key: InboxFilterKey, value: string) {
    setValues((current) => ({ ...current, [key]: value }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const params = new URLSearchParams();
    for (const key of INBOX_FILTER_KEYS) {
      const value = values[key].trim();
      if (value) {
        params.set(key, value);
      }
    }
    // 与 URL 解析共用同一套归一化规则：非法枚举、非法日期不会发给后端。
    onApply(parseLeadInboxFilters(params));
  }

  function handleClear() {
    setValues(EMPTY_FORM);
    onClear();
  }

  return (
    <form className="lead-filter-form" role="search" aria-label="筛选线索" onSubmit={handleSubmit}>
      <div className="filter-grid">
        <label className="filter-field filter-field-wide">
          <span>关键词</span>
          <input
            type="search"
            name="q"
            value={values.q}
            onChange={(event) => update("q", event.target.value)}
            placeholder="联系人、公司或消息摘要"
          />
        </label>

        <label className="filter-field">
          <span>来源</span>
          <input
            name="source"
            value={values.source}
            onChange={(event) => update("source", event.target.value)}
            placeholder="例如 website"
          />
        </label>

        <label className="filter-field">
          <span>资格状态</span>
          <select
            name="qualification_state"
            value={values.qualification_state}
            onChange={(event) => update("qualification_state", event.target.value)}
          >
            <option value="">全部资格状态</option>
            {QUALIFICATION_STATES.map((state) => (
              <option key={state} value={state}>
                {QUALIFICATION_LABELS[state]}
              </option>
            ))}
          </select>
        </label>

        <label className="filter-field">
          <span>生命周期状态</span>
          <input
            name="lifecycle_state"
            value={values.lifecycle_state}
            onChange={(event) => update("lifecycle_state", event.target.value)}
            placeholder="例如 new"
          />
        </label>

        <label className="filter-field">
          <span>负责人成员 ID</span>
          <input
            name="assigned_to"
            value={values.assigned_to}
            onChange={(event) => update("assigned_to", event.target.value)}
            placeholder="成员 UUID"
          />
        </label>

        <label className="filter-field">
          <span>创建于之后</span>
          <input
            type="date"
            name="created_after"
            value={values.created_after}
            onChange={(event) => update("created_after", event.target.value)}
          />
        </label>

        <label className="filter-field">
          <span>创建于之前</span>
          <input
            type="date"
            name="created_before"
            value={values.created_before}
            onChange={(event) => update("created_before", event.target.value)}
          />
        </label>
      </div>

      <p className="filter-hint">
        资格状态与生命周期状态是两个独立维度，分别筛选；日期边界按 UTC 零点解释。
      </p>

      <div className="filter-actions">
        <button type="submit" className="button-primary">
          应用筛选
        </button>
        <button type="button" className="button-ghost" onClick={handleClear}>
          清除筛选
        </button>
      </div>
    </form>
  );
}