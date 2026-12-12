"use client";

import {
  ApiError,
  type ApiClient,
  type TeamMember,
} from "@clientflow/api-client";
import { useEffect, useMemo, useState } from "react";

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
    return "批量指派失败，请稍后再试。";
  }
  switch (error.code) {
    case "invalid_lead_ids":
      return "每次最多指派 100 条线索。";
    case "assignee_not_found":
      return "该成员不在当前工作区。";
    case "assignee_inactive":
      return "只能指派活跃成员。";
    case "lead_not_found":
      return "所选线索中有不存在或已删除的线索，请刷新后重试。";
    case "permission_denied":
      return "没有批量指派的权限。";
    default:
      if (error.isUnauthorized) {
        return "登录已过期，请重新登录。";
      }
      return error.message || "批量指派失败，请稍后再试。";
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
    <div className="bulk-assignment-bar" role="region" aria-label="批量指派">
      <span className="bulk-assignment-count">已选 {selectedLeadIds.length} 条线索</span>

      {membersStatus === "error" ? (
        <span className="bulk-assignment-error" role="alert">
          无法加载成员列表。
          <button type="button" className="button-ghost" onClick={retryMembers}>
            重试
          </button>
        </span>
      ) : (
        <label className="bulk-assignment-field">
          <span>负责人</span>
          <select
            value={assignee}
            disabled={pending || membersStatus !== "loaded"}
            onChange={(event) => setAssignee(event.target.value)}
          >
            <option value="">未指派</option>
            {assignableMembers.map((member) => (
              <option key={member.membership_id} value={member.membership_id}>
                {memberLabel(member)}
              </option>
            ))}
          </select>
        </label>
      )}

      <button
        type="button"
        className="button-primary"
        onClick={handleApply}
        disabled={
          pending || membersStatus !== "loaded" || selectedLeadIds.length === 0
        }
      >
        {pending ? "正在应用…" : "应用"}
      </button>
      <button
        type="button"
        className="button-ghost"
        onClick={onCancel}
        disabled={pending}
      >
        取消选择
      </button>

      {error !== null ? (
        <p className="bulk-assignment-error" role="alert">
          {bulkAssignmentErrorText(error)}
        </p>
      ) : null}
    </div>
  );
}