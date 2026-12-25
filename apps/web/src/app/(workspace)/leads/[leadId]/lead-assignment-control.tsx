"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type LeadDetailLead,
  type TeamMember,
} from "@clientflow/api-client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { PendingButton } from "@/components/pending-button";
import { useSession } from "@/components/session-provider";

export interface LeadAssignmentControlProps {
  lead: LeadDetailLead;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

type MembersStatus = "loading" | "loaded" | "error";

function assignmentErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return tr("leads.app-workspace-leads-leadid-lead-assignment-control.1");
  }
  switch (error.code) {
    case "assignee_not_found":
      return tr("leads.app-workspace-leads-leadid-lead-assignment-control.2");
    case "assignee_inactive":
      return tr("leads.app-workspace-leads-leadid-lead-assignment-control.3");
    case "lead_not_found":
      return tr("leads.app-workspace-leads-leadid-lead-assignment-control.4");
    default:
      return error.message || tr("leads.app-workspace-leads-leadid-lead-assignment-control.5");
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
  const { t } = useI18n();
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
      setNotice(response.changed ? t("leads.app-workspace-leads-leadid-lead-assignment-control.6") : t("leads.app-workspace-leads-leadid-lead-assignment-control.7"));
      routerRef.current.refresh();
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="detail-card lead-assignment-card" aria-label={t("leads.app-workspace-leads-leadid-lead-assignment-control.8")}>
      <header className="detail-card-header">
        <h2>{t("leads.app-workspace-leads-leadid-lead-assignment-control.9")}</h2>
      </header>

      {canAssign ? (
        <div className="lead-assignment-controls">
          <label className="filter-field" htmlFor={`lead-assignee-${lead.id}`}>
            {t("leads.app-workspace-leads-leadid-lead-assignment-control.10")}<select
              id={`lead-assignee-${lead.id}`}
              value={selected}
              onChange={(event) => setSelected(event.target.value)}
              disabled={pending || membersStatus === "loading"}
            >
              <option value="">{t("leads.app-workspace-leads-leadid-lead-assignment-control.11")}</option>
              {options.map((member) => (
                <option key={member.membership_id} value={member.membership_id}>
                  {memberLabel(member)}
                  {member.status !== "active" ? t("leads.app-workspace-leads-leadid-lead-assignment-control.12") : ""}
                </option>
              ))}
            </select>
          </label>
          <PendingButton
            variant="primary"
            onClick={() => {
              void handleSave();
            }}
            pending={pending}
            pendingLabel={t("leads.app-workspace-leads-leadid-lead-assignment-control.13")}
            disabled={membersStatus === "loading"}
          >
            {t("leads.app-workspace-leads-leadid-lead-assignment-control.14")}
          </PendingButton>
        </div>
      ) : (
        <p className="lead-assignment-readonly">
          {assignee ? memberLabel(assignee) : assignedId ? t("leads.app-workspace-leads-leadid-lead-assignment-control.15", { v0: assignedId.slice(0, 8) }) : t("leads.app-workspace-leads-leadid-lead-assignment-control.16")}
        </p>
      )}

      {canAssign && !assignee && !assignedId ? (
        <p className="lead-assignment-hint">{t("leads.app-workspace-leads-leadid-lead-assignment-control.17")}</p>
      ) : null}
      {membersStatus === "error" ? (
        <p className="lead-assignment-hint" role="status">
          {t("leads.app-workspace-leads-leadid-lead-assignment-control.18")}</p>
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
