import {
  ApiError,
  type ApiClient,
  type LeadActivityResponse,
  type LeadDetailResponse,
} from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LeadDetailView } from "../lead-detail-view";

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  permissions: [] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/leads/lead-1",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

function makeDetail(): LeadDetailResponse {
  return {
    lead: {
      id: "lead-1",
      source: "website",
      source_external_id: "form-42",
      message_summary: "想了解企业版报价",
      lifecycle_state: "new",
      qualification_state: "needs_review",
      assigned_membership_id: null,
      created_at: "2026-12-07T02:00:00Z",
      updated_at: "2026-12-07T03:00:00Z",
    },
    contact: { id: "contact-1", display_name: "王小明", company: "ACME" },
    latest_extraction: null,
    latest_routing: null,
    latest_review: null,
    crm_write: null,
  };
}

function makeActivity(
  overrides: Partial<LeadActivityResponse> = {},
): LeadActivityResponse {
  return {
    lead_id: "lead-1",
    events: [
      {
        id: "event-1",
        activity_type: "created",
        actor_type: "system",
        actor_id: null,
        summary: "线索由网站表单创建",
        payload_metadata: null,
        occurred_at: "2026-12-07T02:00:00Z",
      },
    ],
    next_cursor: null,
    has_more: false,
    ...overrides,
  };
}

function problem(status: number, code: string, detail: string): ApiError {
  return new ApiError(
    status,
    {
      type: "about:blank",
      title: "Error",
      status,
      status_label: "error",
      code,
      detail,
    },
    "POST /api/v1/leads/lead-1/notes",
  );
}

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    listLeads: vi.fn(),
    getLead: vi.fn(async () => makeDetail()),
    listLeadActivity: vi.fn(async () => makeActivity()),
    listTeamMembers: vi.fn(async () => ({ items: [] })),
    assignLead: vi.fn(),
    addLeadNote: vi.fn(async () => ({
      id: "event-new",
      note: "客户已确认预算",
      occurred_at: "2026-12-13T02:00:00Z",
    })),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

beforeEach(() => {
  mocks.replace.mockReset();
  mocks.permissions = [];
});

describe("添加备注权限", () => {
  it("没有 lead:write 时只显示时间线，不显示表单", async () => {
    render(<LeadDetailView leadId="lead-1" client={makeClient()} />);

    expect(await screen.findByText("线索由网站表单创建")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "添加备注" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("备注内容")).not.toBeInTheDocument();
  });

  it("具备 lead:write 时显示备注表单", async () => {
    mocks.permissions = ["lead:read", "lead:write"];

    render(<LeadDetailView leadId="lead-1" client={makeClient()} />);

    expect(await screen.findByRole("heading", { name: "添加备注" })).toBeInTheDocument();
    expect(screen.getByLabelText("备注内容")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "添加备注" })).toBeInTheDocument();
  });
});

describe("添加备注提交", () => {
  it("空输入前端校验，不发请求", async () => {
    mocks.permissions = ["lead:write"];
    const addLeadNote = vi.fn();
    const client = makeClient({ addLeadNote });
    const user = userEvent.setup();

    render(<LeadDetailView leadId="lead-1" client={client} />);

    await screen.findByText("线索由网站表单创建");
    await user.click(screen.getByRole("button", { name: "添加备注" }));

    expect(await screen.findByText("请输入备注内容。")).toBeInTheDocument();
    expect(addLeadNote).not.toHaveBeenCalled();
  });

  it("提交去空白后的正文并在成功后插入时间线顶部", async () => {
    mocks.permissions = ["lead:write"];
    const addLeadNote = vi.fn(async () => ({
      id: "event-new",
      note: "客户已确认预算",
      occurred_at: "2026-12-13T02:00:00Z",
    }));
    const client = makeClient({ addLeadNote });
    const user = userEvent.setup();

    const { container } = render(<LeadDetailView leadId="lead-1" client={client} />);

    await screen.findByText("线索由网站表单创建");
    await user.type(screen.getByLabelText("备注内容"), "  客户已确认预算  ");
    await user.click(screen.getByRole("button", { name: "添加备注" }));

    await waitFor(() => {
      expect(addLeadNote).toHaveBeenCalledWith("lead-1", { note: "客户已确认预算" });
    });
    expect(await screen.findByText("备注已添加")).toBeInTheDocument();
    expect(screen.getByLabelText("备注内容")).toHaveValue("");
    expect(screen.getByText("0/500")).toBeInTheDocument();

    const timelineItems = container.querySelectorAll(".timeline > .timeline-item");
    expect(timelineItems).toHaveLength(2);
    expect(timelineItems[0]?.textContent).toContain("客户已确认预算");
    expect(timelineItems[0]?.textContent).toContain("备注");
    expect(timelineItems[1]?.textContent).toContain("线索由网站表单创建");
  });

  it("422 invalid_note 按 problem-details 显示中文", async () => {
    mocks.permissions = ["lead:write"];
    const client = makeClient({
      addLeadNote: vi.fn(async () => {
        throw problem(422, "invalid_note", "A note must contain between 1 and 500 characters.");
      }),
    });
    const user = userEvent.setup();

    render(<LeadDetailView leadId="lead-1" client={client} />);

    await screen.findByText("线索由网站表单创建");
    await user.type(screen.getByLabelText("备注内容"), "太短？");
    await user.click(screen.getByRole("button", { name: "添加备注" }));

    expect(await screen.findByText("备注需为 1–500 个字符。")).toBeInTheDocument();
    expect(screen.queryByText("备注已添加")).not.toBeInTheDocument();
    // 失败时保留输入，便于修改后重试。
    expect(screen.getByLabelText("备注内容")).toHaveValue("太短？");
  });

  it("404 lead_not_found 显示线索不存在", async () => {
    mocks.permissions = ["lead:write"];
    const client = makeClient({
      addLeadNote: vi.fn(async () => {
        throw problem(404, "lead_not_found", "Lead not found.");
      }),
    });
    const user = userEvent.setup();

    render(<LeadDetailView leadId="lead-1" client={client} />);

    await screen.findByText("线索由网站表单创建");
    await user.type(screen.getByLabelText("备注内容"), "客户回访");
    await user.click(screen.getByRole("button", { name: "添加备注" }));

    expect(await screen.findByText("线索不存在或已被删除。")).toBeInTheDocument();
  });
});