"use client";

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
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { useSession } from "@/components/session-provider";

import { formatIntegrationDateTime } from "../integration-format";

export interface TeamSectionProps {
  /** 测试注入假客户端；生产默认由父组件传入同源代理客户端。 */
  client: ApiClient;
}

type LoadStatus = "loading" | "loaded" | "error";

const ROLE_LABELS: Record<TeamMemberRole, string> = {
  owner: "所有者",
  admin: "管理员",
  operator: "操作员",
  viewer: "只读",
};

const STATUS_LABELS: Record<TeamMemberStatus, string> = {
  invited: "邀请中",
  active: "活跃",
  suspended: "已暂停",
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
      return "不能暂停最后一个活跃所有者；请先设置另一位所有者。";
    case "cannot_modify_self":
      return "不能修改自己的成员关系。";
    case "owner_role_immutable":
      return "所有者角色只能通过所有权转移更改。";
    case "owner_role_requires_transfer":
      return "设置所有者需要走所有权转移流程，不能在这里直接修改。";
    case "membership_not_found":
      return "该成员已不在当前工作区，请刷新列表。";
    case "member_exists":
      return "该邮箱已是工作区成员。";
    case "invitation_exists":
      return "该邮箱已存在待接受的邀请。";
    case "user_disabled":
      return "该用户已被禁用，无法邀请。";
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
        <h3 id="team-invite-heading">邀请成员</h3>
        <p>
          本版本不会发送邮件。创建邀请后，请把登录方式告知对方；对方首次登录时会按邮箱绑定账号。
        </p>
      </div>
      <div className="team-invite-fields">
        <label>
          邮箱
          <input
            type="email"
            required
            autoComplete="off"
            value={email}
            disabled={pending}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label>
          显示名称（可选）
          <input
            type="text"
            autoComplete="off"
            value={displayName}
            disabled={pending}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        <label>
          角色
          <select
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
        <button type="submit" disabled={pending}>
          {pending ? "正在邀请…" : "发送邀请"}
        </button>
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
    return { label: "暂停", status: "suspended", notice: "已暂停" };
  }
  if (member.status === "invited") {
    return { label: "接受邀请", status: "active", notice: "已接受邀请" };
  }
  return { label: "恢复", status: "active", notice: "已恢复" };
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
          {isSelf ? "（你）" : ""}
        </span>
      </td>
      <td>
        {editable && !isOwner ? (
          <span className="team-role-editor">
            <select
              aria-label={`角色：${member.email}`}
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
              保存角色
            </button>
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
                ? "不能暂停最后一个活跃所有者"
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
            {isSelf ? "自己的成员关系只能由其他管理员修改" : "只读"}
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
          ? `已把 ${updated.email} 的角色改为${ROLE_LABELS[updated.role]}。`
          : request.status === "suspended"
            ? `已暂停 ${updated.email}。`
            : `已恢复 ${updated.email} 的访问。`;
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
        `邀请已创建：${invited.email}（邀请中）。请把登录方式告知对方；本版本不发邮件。`,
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
          <h2 id="team-heading">团队成员</h2>
          <p>
            查看当前工作区的全部成员。管理员可以调整角色或暂停成员；所有者角色只能通过所有权转移更改，任何人都不能修改自己的成员关系。
          </p>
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
          当前角色为只读：可以查看团队成员，不能调整角色或状态。
        </p>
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

      {status === "loading" ? <LoadingState label="正在加载团队成员…" /> : null}

      {status === "loaded" && items.length === 0 ? (
        <EmptyState
          title="还没有团队成员"
          description="邀请成员加入工作区后，他们会显示在这里。"
        />
      ) : null}

      {status === "loaded" && items.length > 0 ? (
        <div className="table-scroll">
          <table className="integration-mapping-table team-table">
            <thead>
              <tr>
                <th scope="col">成员</th>
                <th scope="col">角色</th>
                <th scope="col">状态</th>
                <th scope="col">加入时间</th>
                <th scope="col">操作</th>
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
          subject="团队成员"
          onRetry={() => void reload()}
        />
      ) : null}
    </section>
  );
}
