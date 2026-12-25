"use client";

import { useI18n } from "@/components/i18n-provider";
import { Select } from "@/components/ui/select";
import { tr } from "@/lib/i18n/translate";

import {
  ApiError,
  type ApiClient,
  type TeamMember,
} from "@clientflow/api-client";
import { useEffect, useMemo, useState } from "react";

import { PendingButton } from "@/components/pending-button";

export interface LeadBulkAssignmentBarProps {
  selectedLeadIds: readonly string[];
  /** 测试注入假客户端；生产默认由父组件传入同源代理客户端。 */
  client: ApiClient;
  /** 全部成功或全部回滚后回调；参数是实际发生变化的条数。 */
  onAssigned: (changed: number) => void;
  onCancel: () => void;
}

type MembersStatus = "loading" | "loaded" | "error";

function memberLabel(member: TeamMember): string {
  return member.display_name || member.email;
}

function bulkAssignmentErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.1");
  }
  switch (error.code) {
    case "invalid_lead_ids":
      return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.2");
    case "assignee_not_found":
      return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.3");
    case "assignee_inactive":
      return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.4");
    case "lead_not_found":
      return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.5");
    case "permission_denied":
      return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.6");
    default:
      if (error.isUnauthorized) {
        return tr("leads.app-workspace-leads-lead-bulk-assignment-bar.7");
      }
      return error.message || tr("leads.app-workspace-leads-lead-bulk-assignment-bar.8");
  }
}

/**
 * 收件箱批量指派栏（CF-167）。
 *
 * 只在有选中线索时渲染；成员列表按需加载，选项仅包含 active 成员与
 * 「未指派」。提交调用批量接口，全部成功或全部回滚，提交中禁止重复提交。
 */
export function LeadBulkAssignmentBar({
  selectedLeadIds,
  client,
  onAssigned,
  onCancel,
}: LeadBulkAssignmentBarProps) {
  const { t } = useI18n();
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [membersStatus, setMembersStatus] = useState<MembersStatus>("loading");
  const [membersReloadToken, setMembersReloadToken] = useState(0);
  const [assignee, setAssignee] = useState<string>("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    client.listTeamMembers().then(
      (response) => {
        if (active) {
          setMembers(response.items);
          setMembersStatus("loaded");
        }
      },
      () => {
        if (active) {
          setMembers([]);
          setMembersStatus("error");
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, membersReloadToken]);

  const assignableMembers = useMemo(
    () => members.filter((member) => member.status === "active"),
    [members],
  );

  function retryMembers() {
    setMembersStatus("loading");
    setMembersReloadToken((token) => token + 1);
  }

  async function handleApply() {
    if (pending || membersStatus !== "loaded" || selectedLeadIds.length === 0) {
      return;
    }
    setPending(true);
    setError(null);
    try {
      const response = await client.assignLeads({
        lead_ids: [...selectedLeadIds],
        assignee_membership_id: assignee === "" ? null : assignee,
      });
      onAssigned(response.changed);
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="bulk-assignment-bar" role="region" aria-label={t("leads.app-workspace-leads-lead-bulk-assignment-bar.9")}>
      <span className="bulk-assignment-count">{t("leads.app-workspace-leads-lead-bulk-assignment-bar.10")}{" "}{selectedLeadIds.length} {t("leads.app-workspace-leads-lead-bulk-assignment-bar.11")}</span>

      {membersStatus === "error" ? (
        <span className="bulk-assignment-error" role="alert">
          {t("leads.app-workspace-leads-lead-bulk-assignment-bar.12")}<button type="button" className="button-ghost" onClick={retryMembers}>
            {t("leads.app-workspace-leads-lead-bulk-assignment-bar.13")}</button>
        </span>
      ) : (
        <label className="bulk-assignment-field">
          <span>{t("leads.app-workspace-leads-lead-bulk-assignment-bar.14")}</span>
          <Select
            value={assignee}
            disabled={pending || membersStatus !== "loaded"}
            onChange={(value) => setAssignee(value)}
            options={[
              { value: "", label: t("leads.app-workspace-leads-lead-bulk-assignment-bar.15") },
              ...assignableMembers.map((member) => ({
                value: member.membership_id,
                label: memberLabel(member),
              })),
            ]}
          />
        </label>
      )}

      <PendingButton
        variant="primary"
        onClick={handleApply}
        pending={pending}
        pendingLabel={t("leads.app-workspace-leads-lead-bulk-assignment-bar.16")}
        disabled={membersStatus !== "loaded" || selectedLeadIds.length === 0}
      >
        {t("leads.app-workspace-leads-lead-bulk-assignment-bar.17")}
      </PendingButton>
      <button
        type="button"
        className="button-ghost"
        onClick={onCancel}
        disabled={pending}
      >
        {t("leads.app-workspace-leads-lead-bulk-assignment-bar.18")}</button>

      {error !== null ? (
        <p className="bulk-assignment-error" role="alert">
          {bulkAssignmentErrorText(error)}
        </p>
      ) : null}
    </div>
  );
}