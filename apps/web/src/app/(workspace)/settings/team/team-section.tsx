"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import {
  ApiError,
  type ApiClient,
  type InviteTeamMemberRequest,
  type TeamMember,
  type TeamMemberRole,
  type TeamMemberStatus,
  type UpdateTeamMemberRequest,
} from "@clientflow/api-client";
import { useEffect, useState } from "react";

import { EmptyState, LoadingState } from "@/components/async-state";
import { UsersIcon } from "@/components/empty-state-icons";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { PendingButton } from "@/components/pending-button";
import { useSession } from "@/components/session-provider";

import { formatIntegrationDateTime } from "../integration-format";

export interface TeamSectionProps {
  /** 测试注入假客户端；生产默认由父组件传入同源代理客户端。 */
  client: ApiClient;
}

type LoadStatus = "loading" | "loaded" | "error";

const ROLE_LABELS: Record<TeamMemberRole, string> = {
  get owner() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.1");
  },
  get admin() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.2");
  },
  get operator() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.3");
  },
  get viewer() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.4");
  },
};

const STATUS_LABELS: Record<TeamMemberStatus, string> = {
  get invited() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.5");
  },
  get active() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.6");
  },
  get suspended() {
    return tr("settingsAdmin.app-workspace-settings-team-team-section.7");
  },
};

const ASSIGNABLE_ROLES: Exclude<TeamMemberRole, "owner">[] = [
  "admin",
  "operator",
  "viewer",
];

/** 已知业务冲突的中文提示；其他错误交给通用错误组件。 */
function knownTeamError(error: unknown): string | null {
  if (!(error instanceof ApiError)) {
    return null;
  }
  switch (error.code) {
    case "last_owner":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.8");
    case "cannot_modify_self":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.9");
    case "owner_role_immutable":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.10");
    case "owner_role_requires_transfer":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.11");
    case "membership_not_found":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.12");
    case "member_exists":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.13");
    case "invitation_exists":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.14");
    case "user_disabled":
      return tr("settingsAdmin.app-workspace-settings-team-team-section.15");
    default:
      return null;
  }
}

const ROLE_ORDER: Record<TeamMemberRole, number> = {
  owner: 0,
  admin: 1,
  operator: 2,
  viewer: 3,
};

/** 按服务端顺序（角色权重、邮箱）插入新成员，避免刷新整张表。 */
function insertMember(items: TeamMember[], member: TeamMember): TeamMember[] {
  const remaining = items.filter(
    (current) => current.membership_id !== member.membership_id,
  );
  return [...remaining, member].sort(
    (left, right) =>
      ROLE_ORDER[left.role] - ROLE_ORDER[right.role] ||
      left.email.localeCompare(right.email),
  );
}

interface InviteMemberFormProps {
  pending: boolean;
  error: unknown;
  /** 返回 ``true`` 表示邀请已创建，表单随后清空；失败时保留输入。 */
  onSubmit: (request: InviteTeamMemberRequest) => Promise<boolean>;
}

/** 邀请成员（CF-159）。本版本只创建邀请记录，不发邮件、不生成链接。 */
function InviteMemberForm({ pending, error, onSubmit }: InviteMemberFormProps) {
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<Exclude<TeamMemberRole, "owner">>("operator");

  const knownError = knownTeamError(error);

  return (
    <form
      className="team-invite-form"
      aria-labelledby="team-invite-heading"
      onSubmit={(event) => {
        event.preventDefault();
        const trimmed = email.trim();
        if (!trimmed) {
          return;
        }
        const request: InviteTeamMemberRequest = { email: trimmed, role };
        const name = displayName.trim();
        if (name) {
          request.display_name = name;
        }
        void onSubmit(request).then((created) => {
          if (created) {
            setEmail("");
            setDisplayName("");
            setRole("operator");
          }
        });
      }}
    >
      <div className="team-invite-header">
        <h3 id="team-invite-heading">{t("settingsAdmin.app-workspace-settings-team-team-section.16")}</h3>
        <p>
          {t("settingsAdmin.app-workspace-settings-team-team-section.17")}</p>
      </div>
      <div className="team-invite-fields">
        <label>
          {t("settingsAdmin.app-workspace-settings-team-team-section.18")}<input
            type="email"
            required
            autoComplete="off"
            value={email}
            disabled={pending}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label>
          {t("settingsAdmin.app-workspace-settings-team-team-section.19")}<input
            type="text"
            autoComplete="off"
            value={displayName}
            disabled={pending}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        <label>
          {t("settingsAdmin.app-workspace-settings-team-team-section.20")}<select
            value={role}
            disabled={pending}
            onChange={(event) =>
              setRole(event.target.value as Exclude<TeamMemberRole, "owner">)
            }
          >
            {ASSIGNABLE_ROLES.map((assignable) => (
              <option key={assignable} value={assignable}>
                {ROLE_LABELS[assignable]}
              </option>
            ))}
          </select>
        </label>
        <PendingButton
          type="submit"
          pending={pending}
          pendingLabel={t("settingsAdmin.app-workspace-settings-team-team-section.21")}
        >
          {t("settingsAdmin.app-workspace-settings-team-team-section.22")}
        </PendingButton>
      </div>
      {knownError ? (
        <p className="api-error" role="alert">
          {knownError}
        </p>
      ) : error ? (
        <IntegrationErrorNotice error={error} context="action" />
      ) : null}
    </form>
  );
}

function statusAction(member: TeamMember): {
  label: string;
  status: "active" | "suspended";
  notice: string;
} {
  if (member.status === "active") {
    return { label: tr("settingsAdmin.app-workspace-settings-team-team-section.23"), status: "suspended", notice: tr("settingsAdmin.app-workspace-settings-team-team-section.24") };
  }
  if (member.status === "invited") {
    return { label: tr("settingsAdmin.app-workspace-settings-team-team-section.25"), status: "active", notice: tr("settingsAdmin.app-workspace-settings-team-team-section.26") };
  }
  return { label: tr("settingsAdmin.app-workspace-settings-team-team-section.27"), status: "active", notice: tr("settingsAdmin.app-workspace-settings-team-team-section.28") };
}

interface TeamMemberRowProps {
  member: TeamMember;
  isSelf: boolean;
  canManage: boolean;
  /** 该成员是当前唯一活跃所有者：暂停操作必须禁用。 */
  isLastActiveOwner: boolean;
  pending: boolean;
  onUpdate: (membershipId: string, request: UpdateTeamMemberRequest) => Promise<void>;
}

function TeamMemberRow({
  member,
  isSelf,
  canManage,
  isLastActiveOwner,
  pending,
  onUpdate,
}: TeamMemberRowProps) {
  const { t } = useI18n();
  const [roleDraft, setRoleDraft] = useState<Exclude<TeamMemberRole, "owner">>(
    member.role === "owner" ? "admin" : member.role,
  );

  const editable = canManage && !isSelf;
  const isOwner = member.role === "owner";
  const action = statusAction(member);
  const suspendBlocked = action.status === "suspended" && isLastActiveOwner;

  return (
    <tr>
      <td>
        <strong>{member.email}</strong>
        <span className="team-member-name">
          {member.display_name ? ` · ${member.display_name}` : ""}
          {isSelf ? t("settingsAdmin.app-workspace-settings-team-team-section.29") : ""}
        </span>
      </td>
      <td>
        {editable && !isOwner ? (
          <span className="team-role-editor">
            <select
              aria-label={t("settingsAdmin.app-workspace-settings-team-team-section.30", { v0: member.email })}
              value={roleDraft}
              disabled={pending}
              onChange={(event) =>
                setRoleDraft(event.target.value as Exclude<TeamMemberRole, "owner">)
              }
            >
              {ASSIGNABLE_ROLES.map((role) => (
                <option key={role} value={role}>
                  {ROLE_LABELS[role]}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={pending || roleDraft === member.role}
              onClick={() => void onUpdate(member.membership_id, { role: roleDraft })}
            >
              {t("settingsAdmin.app-workspace-settings-team-team-section.31")}</button>
          </span>
        ) : (
          <span>{ROLE_LABELS[member.role]}</span>
        )}
      </td>
      <td>{STATUS_LABELS[member.status]}</td>
      <td>{formatIntegrationDateTime(member.created_at)}</td>
      <td>
        {editable ? (
          <button
            type="button"
            disabled={pending || suspendBlocked}
            title={
              suspendBlocked
                ? t("settingsAdmin.app-workspace-settings-team-team-section.32")
                : undefined
            }
            onClick={() =>
              void onUpdate(member.membership_id, { status: action.status })
            }
          >
            {action.label}
          </button>
        ) : (
          <span className="team-readonly-hint">
            {isSelf ? t("settingsAdmin.app-workspace-settings-team-team-section.33") : t("settingsAdmin.app-workspace-settings-team-team-section.34")}
          </span>
        )}
      </td>
    </tr>
  );
}

/**
 * 团队与角色（CF-158）。
 *
 * 列表与角色全部来自服务端；``team:manage`` 只决定是否显示编辑控件，真正的
 * 拒绝由服务端 403/409 决定。所有者角色与自己的成员关系在后端也不可修改。
 */
export function TeamSection({ client }: TeamSectionProps) {
  const { t } = useI18n();
  const { permissions, tenant } = useSession();
  const canManage = permissions.includes("team:manage");
  const currentMembershipId = tenant?.membership_id ?? null;

  const [status, setStatus] = useState<LoadStatus>("loading");
  const [items, setItems] = useState<TeamMember[]>([]);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [inviting, setInviting] = useState(false);
  const [inviteError, setInviteError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    client.listTeamMembers().then(
      (response) => {
        if (active) {
          setItems(response.items);
          setLoadError(null);
          setStatus("loaded");
        }
      },
      (error: unknown) => {
        if (active) {
          setLoadError(error);
          setStatus("error");
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  async function reload() {
    setStatus("loading");
    setLoadError(null);
    try {
      const response = await client.listTeamMembers();
      setItems(response.items);
      setStatus("loaded");
    } catch (error) {
      setLoadError(error);
      setStatus("error");
    }
  }

  async function handleUpdate(
    membershipId: string,
    request: UpdateTeamMemberRequest,
  ): Promise<void> {
    setActionError(null);
    setNotice(null);
    setPendingId(membershipId);
    try {
      const updated = await client.updateTeamMember(membershipId, request);
      setItems((current) =>
        current.map((member) =>
          member.membership_id === updated.membership_id ? updated : member,
        ),
      );
      const description =
        request.role !== undefined
          ? t("settingsAdmin.app-workspace-settings-team-team-section.35", { v0: updated.email, v1: ROLE_LABELS[updated.role] })
          : request.status === "suspended"
            ? t("settingsAdmin.app-workspace-settings-team-team-section.36", { v0: updated.email })
            : t("settingsAdmin.app-workspace-settings-team-team-section.37", { v0: updated.email });
      setNotice(description);
    } catch (error) {
      setActionError(error);
    } finally {
      setPendingId(null);
    }
  }

  async function handleInvite(request: InviteTeamMemberRequest): Promise<boolean> {
    setInviteError(null);
    setActionError(null);
    setNotice(null);
    setInviting(true);
    try {
      const invited = await client.inviteTeamMember(request);
      setItems((current) => insertMember(current, invited));
      setNotice(
        t("settingsAdmin.app-workspace-settings-team-team-section.38", { v0: invited.email }),
      );
      return true;
    } catch (error) {
      setInviteError(error);
      return false;
    } finally {
      setInviting(false);
    }
  }

  const activeOwnerCount = items.filter(
    (member) => member.role === "owner" && member.status === "active",
  ).length;

  return (
    <section className="integration-section" aria-labelledby="team-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="team-heading">{t("settingsAdmin.app-workspace-settings-team-team-section.39")}</h2>
          <p>
            {t("settingsAdmin.app-workspace-settings-team-team-section.40")}</p>
        </div>
      </header>

      {canManage ? (
        <InviteMemberForm
          pending={inviting}
          error={inviteError}
          onSubmit={handleInvite}
        />
      ) : (
        <p className="integration-readonly-banner">
          {t("settingsAdmin.app-workspace-settings-team-team-section.41")}</p>
      )}

      {notice ? (
        <p className="team-notice" role="status">
          {notice}
        </p>
      ) : null}

      {actionError ? (
        knownTeamError(actionError) ? (
          <p className="api-error" role="alert">
            {knownTeamError(actionError)}
          </p>
        ) : (
          <IntegrationErrorNotice error={actionError} context="action" />
        )
      ) : null}

      {status === "loading" ? <LoadingState label={t("settingsAdmin.app-workspace-settings-team-team-section.42")} /> : null}

      {status === "loaded" && items.length === 0 ? (
        <EmptyState
          title={t("settingsAdmin.app-workspace-settings-team-team-section.43")}
          description={t("settingsAdmin.app-workspace-settings-team-team-section.44")}
          icon={<UsersIcon />}
        />
      ) : null}

      {status === "loaded" && items.length > 0 ? (
        <div className="table-scroll">
          <table className="integration-mapping-table team-table">
            <thead>
              <tr>
                <th scope="col">{t("settingsAdmin.app-workspace-settings-team-team-section.45")}</th>
                <th scope="col">{t("settingsAdmin.app-workspace-settings-team-team-section.46")}</th>
                <th scope="col">{t("settingsAdmin.app-workspace-settings-team-team-section.47")}</th>
                <th scope="col">{t("settingsAdmin.app-workspace-settings-team-team-section.48")}</th>
                <th scope="col">{t("settingsAdmin.app-workspace-settings-team-team-section.49")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((member) => (
                <TeamMemberRow
                  key={`${member.membership_id}:${member.role}`}
                  member={member}
                  isSelf={member.membership_id === currentMembershipId}
                  canManage={canManage}
                  isLastActiveOwner={
                    member.role === "owner" &&
                    member.status === "active" &&
                    activeOwnerCount <= 1
                  }
                  pending={pendingId === member.membership_id}
                  onUpdate={handleUpdate}
                />
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {status === "error" && loadError ? (
        <IntegrationErrorNotice
          error={loadError}
          context="load"
          subject={t("settingsAdmin.app-workspace-settings-team-team-section.50")}
          onRetry={() => void reload()}
        />
      ) : null}
    </section>
  );
}
