import {
  ApiError,
  type ApiClient,
  type LeadDetailLead,
  type TeamMember,
} from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  refresh: vi.fn(),
  permissions: ["lead:assign"] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), refresh: mocks.refresh }),
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { LeadAssignmentControl } from "../lead-assignment-control";
import { chooseOption } from "@/test-utils/__tests__/select";

const LEAD: LeadDetailLead = {
  id: "lead-1",
  source: "web_form",
  source_external_id: "src-1",
  message_summary: "想了解企业版报价",
  lifecycle_state: "new",
  qualification_state: "needs_review",
  assigned_membership_id: "m-1",
  created_at: "2026-12-10T02:00:00Z",
  updated_at: "2026-12-10T03:00:00Z",
};

function member(overrides: Partial<TeamMember>): TeamMember {
  return {
    membership_id: "m-1",
    user_id: "u-1",
    email: "member@example.test",
    display_name: "成员",
    role: "operator",
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

const MEMBERS: TeamMember[] = [
  member({ membership_id: "m-1", email: "zhang@example.test", display_name: "张三" }),
  member({ membership_id: "m-2", email: "li@example.test", display_name: "李四" }),
  member({
    membership_id: "m-3",
    email: "wang@example.test",
    display_name: "王五",
    status: "suspended",
  }),
];

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    listLeads: vi.fn(),
    getLead: vi.fn(),
    listLeadActivity: vi.fn(),
    listTeamMembers: vi.fn(async () => ({ items: MEMBERS })),
    assignLead: vi.fn(async () => ({
      lead_id: "lead-1",
      assigned_membership_id: "m-2",
      changed: true,
    })),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.permissions = ["lead:assign"];
});

describe("LeadAssignmentControl", () => {
  it("把负责人 membership id 解析为姓名", async () => {
    mocks.permissions = [];
    render(<LeadAssignmentControl lead={LEAD} client={makeClient()} />);

    expect(await screen.findByText("张三")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("保存指派发送选中的成员 id", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<LeadAssignmentControl lead={LEAD} client={client} />);

    const select = await screen.findByRole("combobox");
    await chooseOption(user, select, "m-2");
    await user.click(screen.getByRole("button", { name: "保存负责人" }));

    await waitFor(() =>
      expect(client.assignLead).toHaveBeenCalledWith("lead-1", {
        assignee_membership_id: "m-2",
      }),
    );
    expect(await screen.findByText("负责人已更新。")).toBeInTheDocument();
    expect(mocks.refresh).toHaveBeenCalled();
  });

  it("选择未指派时发送 null", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<LeadAssignmentControl lead={LEAD} client={client} />);

    const select = await screen.findByRole("combobox");
    await chooseOption(user, select, "");
    await user.click(screen.getByRole("button", { name: "保存负责人" }));

    await waitFor(() =>
      expect(client.assignLead).toHaveBeenCalledWith("lead-1", {
        assignee_membership_id: null,
      }),
    );
  });

  it("422 渲染中文原因", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      assignLead: vi.fn(async () => {
        throw new ApiError(
          422,
          {
            title: "Unprocessable Entity",
            status: 422,
            detail: "Only an active member can own a lead.",
            code: "assignee_inactive",
          },
          "PATCH /api/v1/leads/lead-1/assignment",
        );
      }),
    });
    render(<LeadAssignmentControl lead={LEAD} client={client} />);

    const select = await screen.findByRole("combobox");
    await chooseOption(user, select, "m-2");
    await user.click(screen.getByRole("button", { name: "保存负责人" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("只能指派活跃成员。");
  });
});
