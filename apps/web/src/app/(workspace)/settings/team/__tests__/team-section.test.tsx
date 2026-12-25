import {
  ApiError,
  type ApiClient,
  type TeamMember,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  permissions: ["team:read", "team:manage"] as string[],
  membershipId: "m-admin",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({
    permissions: mocks.permissions,
    tenant: { membership_id: mocks.membershipId },
  }),
}));

import { TeamSection } from "../team-section";
import { chooseOption } from "@/test-utils/__tests__/select";

function makeMember(overrides: Partial<TeamMember> = {}): TeamMember {
  return {
    membership_id: "m-owner",
    user_id: "u-owner",
    email: "owner@example.test",
    display_name: "主账号",
    role: "owner",
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

const OWNER = makeMember();
const ADMIN = makeMember({
  membership_id: "m-admin",
  user_id: "u-admin",
  email: "admin@example.test",
  display_name: "后台账号",
  role: "admin",
});
const OPERATOR = makeMember({
  membership_id: "m-op",
  user_id: "u-op",
  email: "op@example.test",
  display_name: "运营账号",
  role: "operator",
});
const SUSPENDED = makeMember({
  membership_id: "m-viewer",
  user_id: "u-viewer",
  email: "viewer@example.test",
  display_name: "观察账号",
  role: "viewer",
  status: "suspended",
});

function makeClient(members: TeamMember[] = [OWNER, ADMIN, OPERATOR, SUSPENDED]) {
  return {
    listTeamMembers: vi.fn(async () => ({ items: members })),
    updateTeamMember: vi.fn(async (membershipId: string, request: object) => ({
      ...(members.find((member) => member.membership_id === membershipId) ?? OWNER),
      ...request,
    })),
    inviteTeamMember: vi.fn(
      async (request: {
        email: string;
        display_name?: string;
        role: TeamMember["role"];
      }) =>
        makeMember({
          membership_id: "m-invited",
          user_id: "u-invited",
          email: request.email,
          display_name: request.display_name ?? request.email.split("@")[0],
          role: request.role,
          status: "invited",
        }),
    ),
  } as unknown as ApiClient & {
    listTeamMembers: ReturnType<typeof vi.fn>;
    updateTeamMember: ReturnType<typeof vi.fn>;
    inviteTeamMember: ReturnType<typeof vi.fn>;
  };
}

function rowOf(email: string): HTMLElement {
  const cell = screen.getByText(email);
  const row = cell.closest("tr");
  if (!row) {
    throw new Error(`找不到 ${email} 所在行`);
  }
  return row;
}

async function renderSection(client: ApiClient) {
  render(<TeamSection client={client} />);
  await screen.findByText("owner@example.test");
}

describe("团队与角色区块", () => {
  beforeEach(() => {
    mocks.permissions = ["team:read", "team:manage"];
    mocks.membershipId = "m-admin";
  });

  it("渲染成员、中文角色与状态", async () => {
    const client = makeClient();
    await renderSection(client);

    expect(within(rowOf("owner@example.test")).getByText("所有者")).toBeInTheDocument();
    expect(within(rowOf("admin@example.test")).getByText("管理员")).toBeInTheDocument();
    expect(within(rowOf("op@example.test")).getByText("操作员")).toBeInTheDocument();
    expect(within(rowOf("viewer@example.test")).getByText("只读")).toBeInTheDocument();
    expect(within(rowOf("viewer@example.test")).getByText("已暂停")).toBeInTheDocument();
    expect(within(rowOf("op@example.test")).getByText("活跃")).toBeInTheDocument();
  });

  it("只读角色隐藏全部编辑控件并显示提示", async () => {
    mocks.permissions = ["team:read"];
    await renderSection(makeClient());

    expect(screen.getByText(/当前角色为只读/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存角色" })).toBeNull();
    expect(screen.queryByRole("button", { name: "暂停" })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("修改角色发送 PATCH 请求并更新对应行", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    await renderSection(client);

    const row = rowOf("op@example.test");
    await chooseOption(
      user,
      within(row).getByRole("combobox", { name: "角色：op@example.test" }),
      "admin",
    );
    await user.click(within(row).getByRole("button", { name: "保存角色" }));

    await waitFor(() =>
      expect(client.updateTeamMember).toHaveBeenCalledWith("m-op", { role: "admin" }),
    );
    expect(await screen.findByText(/已把 op@example.test 的角色改为管理员/)).toBeInTheDocument();
  });

  it("暂停与恢复成员各自发送 status", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    await renderSection(client);

    await user.click(within(rowOf("op@example.test")).getByRole("button", { name: "暂停" }));
    await waitFor(() =>
      expect(client.updateTeamMember).toHaveBeenCalledWith("m-op", { status: "suspended" }),
    );

    await user.click(
      within(rowOf("viewer@example.test")).getByRole("button", { name: "恢复" }),
    );
    await waitFor(() =>
      expect(client.updateTeamMember).toHaveBeenCalledWith("m-viewer", { status: "active" }),
    );
  });

  it("最后一个活跃所有者的暂停按钮被禁用", async () => {
    await renderSection(makeClient());

    const ownerRow = rowOf("owner@example.test");
    const suspend = within(ownerRow).getByRole("button", { name: "暂停" });
    expect(suspend).toBeDisabled();
    expect(suspend).toHaveAttribute("title", "不能暂停最后一个活跃所有者");
  });

  it("有其他活跃所有者时可以暂停所有者", async () => {
    const secondOwner = makeMember({
      membership_id: "m-owner-2",
      user_id: "u-owner-2",
      email: "owner2@example.test",
      display_name: "第二所有者",
    });
    await renderSection(makeClient([OWNER, secondOwner, ADMIN]));

    expect(
      within(rowOf("owner2@example.test")).getByRole("button", { name: "暂停" }),
    ).toBeEnabled();
  });

  it("自己的行不显示编辑控件", async () => {
    await renderSection(makeClient());

    const selfRow = rowOf("admin@example.test");
    expect(within(selfRow).queryByRole("combobox")).toBeNull();
    expect(
      within(selfRow).queryByRole("button", { name: "保存角色" }),
    ).toBeNull();
    expect(
      within(selfRow).getByText("自己的成员关系只能由其他管理员修改"),
    ).toBeInTheDocument();
  });

  it("409 last_owner 渲染中文提示", async () => {
    const user = userEvent.setup();
    const secondOwner = makeMember({
      membership_id: "m-owner-2",
      user_id: "u-owner-2",
      email: "owner2@example.test",
      display_name: "第二所有者",
    });
    const client = makeClient([OWNER, secondOwner, OPERATOR]);
    client.updateTeamMember.mockRejectedValueOnce(
      new ApiError(
        409,
        {
          status: 409,
          code: "last_owner",
          detail: "The last active owner cannot be suspended.",
        },
        "/api/v1/settings/team/m-owner-2",
      ),
    );
    await renderSection(client);

    await user.click(
      within(rowOf("owner2@example.test")).getByRole("button", { name: "暂停" }),
    );

    expect(
      await screen.findByText("不能暂停最后一个活跃所有者；请先设置另一位所有者。"),
    ).toBeInTheDocument();
  });

  it("加载返回 403 时显示无权限提示", async () => {
    const client = makeClient();
    client.listTeamMembers.mockRejectedValueOnce(
      new ApiError(
        403,
        {
          status: 403,
          code: "permission_denied",
          detail: "The team:read permission is required.",
        },
        "/api/v1/settings/team",
      ),
    );

    render(<TeamSection client={client} />);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
  });
});

describe("邀请成员（CF-159）", () => {
  beforeEach(() => {
    mocks.permissions = ["team:read", "team:manage"];
    mocks.membershipId = "m-admin";
  });

  it("没有 team:manage 时不显示邀请表单", async () => {
    mocks.permissions = ["team:read"];
    await renderSection(makeClient());

    expect(screen.queryByRole("heading", { name: "邀请成员" })).toBeNull();
    expect(screen.queryByLabelText("邮箱")).toBeNull();
  });

  it("提交表单发送请求并在列表中出现「邀请中」成员", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    await renderSection(client);

    await user.type(screen.getByLabelText("邮箱"), "new.person@example.test");
    await user.type(screen.getByLabelText("显示名称（可选）"), "新成员");
    await chooseOption(user, screen.getByRole("combobox", { name: "角色" }), "viewer");
    await user.click(screen.getByRole("button", { name: "发送邀请" }));

    await waitFor(() =>
      expect(client.inviteTeamMember).toHaveBeenCalledWith({
        email: "new.person@example.test",
        display_name: "新成员",
        role: "viewer",
      }),
    );
    expect(
      await screen.findByText(
        /邀请已创建：new\.person@example\.test（邀请中）。请把登录方式告知对方；本版本不发邮件/,
      ),
    ).toBeInTheDocument();
    expect(within(rowOf("new.person@example.test")).getByText("邀请中")).toBeInTheDocument();
    expect(within(rowOf("new.person@example.test")).getByText("只读")).toBeInTheDocument();
    expect(screen.getByLabelText("邮箱")).toHaveValue("");
  });

  it("省略显示名称时不发送该字段", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    await renderSection(client);

    await user.type(screen.getByLabelText("邮箱"), "plain@example.test");
    await user.click(screen.getByRole("button", { name: "发送邀请" }));

    await waitFor(() =>
      expect(client.inviteTeamMember).toHaveBeenCalledWith({
        email: "plain@example.test",
        role: "operator",
      }),
    );
  });

  it("member_exists 渲染中文提示", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    client.inviteTeamMember.mockRejectedValueOnce(
      new ApiError(
        409,
        {
          status: 409,
          code: "member_exists",
          detail: "This email already belongs to a workspace member.",
        },
        "/api/v1/settings/team/invitations",
      ),
    );
    await renderSection(client);

    await user.type(screen.getByLabelText("邮箱"), "op@example.test");
    await user.click(screen.getByRole("button", { name: "发送邀请" }));

    expect(await screen.findByText("该邮箱已是工作区成员。")).toBeInTheDocument();
    expect(screen.getByLabelText("邮箱")).toHaveValue("op@example.test");
  });

  it("提交中禁用按钮，避免重复邀请", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    let resolveInvite: ((member: TeamMember) => void) | undefined;
    client.inviteTeamMember.mockImplementationOnce(
      () =>
        new Promise<TeamMember>((resolve) => {
          resolveInvite = resolve;
        }),
    );
    await renderSection(client);

    await user.type(screen.getByLabelText("邮箱"), "slow@example.test");
    await user.click(screen.getByRole("button", { name: "发送邀请" }));

    const pendingButton = await screen.findByRole("button", { name: "正在邀请…" });
    expect(pendingButton).toBeDisabled();
    expect(client.inviteTeamMember).toHaveBeenCalledTimes(1);

    resolveInvite?.(
      makeMember({
        membership_id: "m-slow",
        user_id: "u-slow",
        email: "slow@example.test",
        role: "operator",
        status: "invited",
      }),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "发送邀请" })).toBeEnabled(),
    );
    expect(client.inviteTeamMember).toHaveBeenCalledTimes(1);
  });
});
