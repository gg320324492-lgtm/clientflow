"use client";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type LeadDetailLead,
  type TeamMember,
} from "@clientflow/api-client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { useSession } from "@/components/session-provider";

export interface LeadAssignmentControlProps {
  lead: LeadDetailLead;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

type MembersStatus = "loading" | "loaded" | "error";

function assignmentErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "指派失败，请稍后再试。";
  }
  switch (error.code) {
    case "assignee_not_found":
      return "该成员不在当前工作区。";
    case "assignee_inactive":
      return "只能指派活跃成员。";
    case "lead_not_found":
      return "线索不存在或已被删除。";
    default:
      return error.message || "指派失败，请稍后再试。";
  }
}

function memberLabel(member: TeamMember): string {
  return member.display_name || member.email;
}

/**
 * 线索负责人（CF-160）。
 *
 * 负责人姓名通过团队读取接口解析；只有具备 ``lead:assign`` 的成员才能修改。
 * 保存后本地立即更新并刷新详情，清空时发送 ``null``。
 */
export function LeadAssignmentControl({ lead, client: injectedClient }: LeadAssignmentControlProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const router = useRouter();
  const routerRef = useRef(router);
  const canAssign = permissions.includes("lead:assign");

  const [members, setMembers] = useState<TeamMember[]>([]);
  const [membersStatus, setMembersStatus] = useState<MembersStatus>("loading");
  const [assignedId, setAssignedId] = useState<string | null>(lead.assigned_membership_id);
  const [selected, setSelected] = useState<string>(lead.assigned_membership_id ?? "");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    routerRef.current = router;
  }, [router]);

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
  }, [client]);

  const assignee = members.find((member) => member.membership_id === assignedId) ?? null;
  const assignable = members.filter((member) => member.status === "active");
  const currentMember =
    assignedId !== null
      ? (members.find((member) => member.membership_id === assignedId) ?? null)
      : null;
  const options =
    currentMember && !assignable.some((member) => member.membership_id === currentMember.membership_id)
      ? [...assignable, currentMember]
      : assignable;

  async function handleSave() {
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      const response = await client.assignLead(lead.id, {
        assignee_membership_id: selected === "" ? null : selected,
      });
      setAssignedId(response.assigned_membership_id);
      setSelected(response.assigned_membership_id ?? "");
      setNotice(response.changed ? "负责人已更新。" : "负责人未变化。");
      routerRef.current.refresh();
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="detail-card lead-assignment-card" aria-label="线索负责人">
      <header className="detail-card-header">
        <h2>负责人</h2>
      </header>

      {canAssign ? (
        <div className="lead-assignment-controls">
          <label className="filter-field" htmlFor={`lead-assignee-${lead.id}`}>
            指派给
            <select
              id={`lead-assignee-${lead.id}`}
              value={selected}
              onChange={(event) => setSelected(event.target.value)}
              disabled={pending || membersStatus === "loading"}
            >
              <option value="">未指派</option>
              {options.map((member) => (
                <option key={member.membership_id} value={member.membership_id}>
                  {memberLabel(member)}
                  {member.status !== "active" ? "（非活跃）" : ""}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="button-primary"
            onClick={() => {
              void handleSave();
            }}
            disabled={pending || membersStatus === "loading"}
          >
            {pending ? "正在保存…" : "保存负责人"}
          </button>
        </div>
      ) : (
        <p className="lead-assignment-readonly">
          {assignee ? memberLabel(assignee) : assignedId ? `成员 ${assignedId.slice(0, 8)}` : "未指派"}
        </p>
      )}

      {canAssign && !assignee && !assignedId ? (
        <p className="lead-assignment-hint">当前线索还没有负责人。</p>
      ) : null}
      {membersStatus === "error" ? (
        <p className="lead-assignment-hint" role="status">
          成员列表加载失败，保存前请刷新页面。
        </p>
      ) : null}
      {notice ? (
        <p className="lead-assignment-notice" role="status">
          {notice}
        </p>
      ) : null}
      {error ? (
        <p className="lead-assignment-error" role="alert">
          {assignmentErrorText(error)}
        </p>
      ) : null}
    </section>
  );
}
