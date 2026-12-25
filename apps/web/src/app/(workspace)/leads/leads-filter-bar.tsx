"use client";

import { useI18n } from "@/components/i18n-provider";

import type { ApiClient, TeamMember } from "@clientflow/api-client";
import { useEffect, useId, useState, type FormEvent } from "react";

import {
  INBOX_FILTER_KEYS,
  LEAD_SOURCE_SUGGESTIONS,
  LIFECYCLE_LABELS,
  LIFECYCLE_STATES,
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

/** 未知生命周期值（例如后端新增取值）原样展示，不自造枚举。 */
function lifecycleOptionLabel(value: string): string {
  return LIFECYCLE_LABELS[value] ?? value;
}

function memberOptionLabel(member: TeamMember): string {
  return member.display_name || member.email;
}

type MembersStatus = "loading" | "loaded" | "failed";

export interface LeadsFilterBarProps {
  filters: LeadInboxFilters;
  onApply: (filters: LeadInboxFilters) => void;
  onClear: () => void;
  /** 用于加载成员下拉；缺省或接口失败时回退为成员 ID 文本输入。 */
  client?: ApiClient;
}

/**
 * 收件箱筛选栏。
 *
 * 资格状态与生命周期状态是两个独立维度，各有自己的字段，绝不合并成一个
 * 「状态」筛选器。提交后由调用方写入 URL，界面状态因此可分享、可后退。
 *
 * CF-207：负责人改用团队成员下拉（提交值仍是 membership id），生命周期
 * 改用已知取值下拉，来源提供候选但保留自由输入；URL 参数语义不变。
 */
export function LeadsFilterBar({ filters, onApply, onClear, client }: LeadsFilterBarProps) {
  const { t } = useI18n();
  const sourceListId = useId();
  // 调用方用 filtersKey 作为 key：URL 变化时表单重新挂载，天然重置为
  // 新筛选值，无需在 effect 中同步状态。
  const [values, setValues] = useState<FormValues>(() => formFromFilters(filters));
  const membersAvailable = Boolean(client && typeof client.listTeamMembers === "function");
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [membersStatus, setMembersStatus] = useState<MembersStatus>(
    membersAvailable ? "loading" : "failed",
  );

  useEffect(() => {
    if (!client || typeof client.listTeamMembers !== "function") {
      return;
    }
    let active = true;
    client.listTeamMembers().then(
      (response) => {
        if (!active) {
          return;
        }
        setMembers(response.items.filter((member) => member.status === "active"));
        setMembersStatus("loaded");
      },
      () => {
        if (!active) {
          return;
        }
        setMembers([]);
        setMembersStatus("failed");
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  // 运行时若客户端在「不可用」与「可用」之间切换，以最新可用性为准。
  const effectiveMembersStatus: MembersStatus =
    !membersAvailable ? "failed" : membersStatus === "failed" ? "failed" : membersStatus;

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

  const currentAssignee = values.assigned_to.trim();
  const assigneeInMembers =
    currentAssignee !== "" && members.some((member) => member.membership_id === currentAssignee);
  const currentLifecycle = values.lifecycle_state.trim();
  const lifecycleInOptions =
    currentLifecycle === "" || LIFECYCLE_STATES.includes(currentLifecycle as (typeof LIFECYCLE_STATES)[number]);

  return (
    <form
      className="lead-filter-form"
      role="search"
      aria-label={t("leads.app-workspace-leads-leads-filter-bar.1")}
      onSubmit={handleSubmit}
    >
      <div className="filter-grid">
        <label className="filter-field filter-field-wide">
          <span>{t("leads.app-workspace-leads-leads-filter-bar.2")}</span>
          <input
            type="search"
            name="q"
            value={values.q}
            onChange={(event) => update("q", event.target.value)}
            placeholder={t("leads.app-workspace-leads-leads-filter-bar.3")}
          />
        </label>

        <label className="filter-field">
          <span>{t("leads.app-workspace-leads-leads-filter-bar.4")}</span>
          <input
            name="source"
            list={sourceListId}
            value={values.source}
            onChange={(event) => update("source", event.target.value)}
            placeholder={t("leads.app-workspace-leads-leads-filter-bar.20")}
            autoComplete="off"
          />
          <datalist id={sourceListId}>
            {LEAD_SOURCE_SUGGESTIONS.map((source) => (
              <option key={source} value={source} />
            ))}
          </datalist>
        </label>

        <label className="filter-field">
          <span>{t("leads.app-workspace-leads-leads-filter-bar.6")}</span>
          <select
            name="qualification_state"
            value={values.qualification_state}
            onChange={(event) => update("qualification_state", event.target.value)}
          >
            <option value="">{t("leads.app-workspace-leads-leads-filter-bar.7")}</option>
            {QUALIFICATION_STATES.map((state) => (
              <option key={state} value={state}>
                {QUALIFICATION_LABELS[state]}
              </option>
            ))}
          </select>
        </label>

        <label className="filter-field">
          <span>{t("leads.app-workspace-leads-leads-filter-bar.8")}</span>
          <select
            name="lifecycle_state"
            value={values.lifecycle_state}
            onChange={(event) => update("lifecycle_state", event.target.value)}
          >
            <option value="">{t("leads.app-workspace-leads-leads-filter-bar.9")}</option>
            {LIFECYCLE_STATES.map((state) => (
              <option key={state} value={state}>
                {lifecycleOptionLabel(state)}
              </option>
            ))}
            {lifecycleInOptions ? null : (
              <option value={currentLifecycle}>{lifecycleOptionLabel(currentLifecycle)}</option>
            )}
          </select>
        </label>

        <label className="filter-field">
          <span>{t("leads.app-workspace-leads-leads-filter-bar.10")}</span>
          {effectiveMembersStatus === "failed" && !membersAvailable ? (
            <input
              name="assigned_to"
              value={values.assigned_to}
              onChange={(event) => update("assigned_to", event.target.value)}
              placeholder={t("leads.app-workspace-leads-leads-filter-bar.11")}
            />
          ) : effectiveMembersStatus === "failed" ? (
            <>
              <input
                name="assigned_to"
                aria-label={t("leads.app-workspace-leads-leads-filter-bar.10")}
                value={values.assigned_to}
                onChange={(event) => update("assigned_to", event.target.value)}
                placeholder={t("leads.app-workspace-leads-leads-filter-bar.11")}
              />
              <small className="filter-field-hint">
                {t("leads.app-workspace-leads-leads-filter-bar.18")}
              </small>
            </>
          ) : (
            <select
              name="assigned_to"
              value={values.assigned_to}
              disabled={effectiveMembersStatus === "loading"}
              onChange={(event) => update("assigned_to", event.target.value)}
            >
              <option value="">
                {effectiveMembersStatus === "loading"
                  ? t("leads.app-workspace-leads-leads-filter-bar.17")
                  : t("leads.app-workspace-leads-leads-filter-bar.11")}
              </option>
              {!assigneeInMembers && currentAssignee !== "" ? (
                <option value={currentAssignee} title={currentAssignee}>
                  {currentAssignee.slice(0, 8)}…
                </option>
              ) : null}
              {members.map((member) => (
                <option key={member.membership_id} value={member.membership_id}>
                  {memberOptionLabel(member)}
                </option>
              ))}
            </select>
          )}
        </label>

        <div
          className="filter-field filter-field-daterange"
          role="group"
          aria-label={t("leads.app-workspace-leads-leads-filter-bar.21")}
        >
          <span className="filter-daterange-label">
            {t("leads.app-workspace-leads-leads-filter-bar.21")}
          </span>
          <div className="filter-daterange-inputs">
            <label>
              <span>{t("leads.app-workspace-leads-leads-filter-bar.12")}</span>
              <input
                type="date"
                name="created_after"
                value={values.created_after}
                onChange={(event) => update("created_after", event.target.value)}
              />
            </label>
            <label>
              <span>{t("leads.app-workspace-leads-leads-filter-bar.13")}</span>
              <input
                type="date"
                name="created_before"
                value={values.created_before}
                onChange={(event) => update("created_before", event.target.value)}
              />
            </label>
          </div>
        </div>
      </div>

      <p className="filter-hint">
        {t("leads.app-workspace-leads-leads-filter-bar.14")}
      </p>

      <div className="filter-actions">
        <button type="submit" className="button-primary">
          {t("leads.app-workspace-leads-leads-filter-bar.15")}
        </button>
        <button type="button" className="button-ghost" onClick={handleClear}>
          {t("leads.app-workspace-leads-leads-filter-bar.16")}
        </button>
      </div>
    </form>
  );
}
