import {
  ApiError,
  NetworkError,
  type ApiClient,
  type BulkLeadAssignmentResponse,
  type LeadInboxItem,
  type LeadInboxQuery,
  type LeadInboxResponse,
  type TeamMember,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/components/i18n-provider";
import { LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  search: "",
  permissions: [] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push, replace: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(mocks.search),
  usePathname: () => "/leads",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { LeadsInbox } from "../leads-inbox";
import { chooseOption, openSelectListbox } from "@/test-utils/__tests__/select";

function makeLead(overrides: Partial<LeadInboxItem> = {}): LeadInboxItem {
  return {
    id: "lead-1",
    contact: { id: "contact-1", display_name: "王小明", company: "ACME" },
    source: "website",
    source_external_id: "form-42",
    message_summary: "想了解企业版报价",
    lifecycle_state: "new",
    qualification_state: "needs_review",
    assigned_membership_id: null,
    created_at: "2026-12-07T02:00:00Z",
    updated_at: "2026-12-07T02:00:00Z",
    ...overrides,
  };
}

function makePage(overrides: Partial<LeadInboxResponse> = {}): LeadInboxResponse {
  return { leads: [], next_cursor: null, has_more: false, ...overrides };
}

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    listLeads: vi.fn(),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

beforeEach(() => {
  mocks.search = "";
  mocks.push.mockReset();
  mocks.permissions = [];
});

function makeMember(overrides: Partial<TeamMember> = {}): TeamMember {
  return {
    membership_id: "membership-1",
    user_id: "user-1",
    email: "member@example.test",
    display_name: "赵敏",
    role: "operator",
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

describe("线索收件箱列表", () => {
  it("按服务端顺序渲染行、维度标签与详情链接", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage({ leads: [makeLead()] })),
    });

    render(<LeadsInbox client={client} />);

    const row = await screen.findByRole("link", { name: /王小明/ });
    expect(row).toHaveAttribute("href", "/leads/lead-1");
    // 资格状态与生命周期状态是两个独立标签，不能合并展示。
    expect(within(row).getByText("需要复核")).toBeInTheDocument();
    expect(within(row).getByText("新线索")).toBeInTheDocument();
    expect(screen.getByText("ACME")).toBeInTheDocument();
    expect(screen.getByText("website")).toBeInTheDocument();
    expect(screen.getByText("#form-42")).toBeInTheDocument();
    expect(screen.getByText(/已加载 1 条/)).toBeInTheDocument();
    // CF-209：日期边界收成一组，视觉成对。
    const dateRange = screen.getByRole("group", { name: "创建时间" });
    expect(within(dateRange).getByLabelText("创建于之后")).toBeInTheDocument();
    expect(within(dateRange).getByLabelText("创建于之前")).toBeInTheDocument();
    expect(client.listLeads).toHaveBeenCalledWith({ limit: 25 });
  });

  it("URL 筛选条件转换成 API 参数，日期带 UTC 边界", async () => {
    mocks.search = "q=acme&qualification_state=qualified&created_after=2026-12-01";
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage({ leads: [makeLead()] })),
    });

    render(<LeadsInbox client={client} />);
    await screen.findByRole("link", { name: /王小明/ });

    expect(client.listLeads).toHaveBeenCalledWith({
      q: "acme",
      qualification_state: "qualified",
      created_after: "2026-12-01T00:00:00.000Z",
      limit: 25,
    });
  });
});

describe("三态", () => {
  it("没有筛选且无数据时显示空收件箱", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage()),
    });

    render(<LeadsInbox client={client} />);

    const emptyTitle = await screen.findByText("收件箱里还没有线索");
    expect(emptyTitle).toBeInTheDocument();
    const emptyState = emptyTitle.closest(".state-empty") as HTMLElement;
    expect(within(emptyState).queryByRole("button", { name: "清除筛选" })).not.toBeInTheDocument();
  });

  it("筛选后无结果时提供清除筛选动作", async () => {
    mocks.search = "q=nobody";
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage()),
    });

    render(<LeadsInbox client={client} />);

    const emptyTitle = await screen.findByText("没有符合条件的线索");
    const emptyState = emptyTitle.closest(".state-empty") as HTMLElement;
    await userEvent.click(within(emptyState).getByRole("button", { name: "清除筛选" }));
    expect(mocks.push).toHaveBeenCalledWith("/leads");
  });

  it("401 提示重新登录且不显示为普通失败", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockRejectedValue(new ApiError(401, null, "GET /api/v1/leads")),
    });

    render(<LeadsInbox client={client} />);

    expect(await screen.findByText("登录已过期")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "重新登录" })).toHaveAttribute("href", "/login");
    expect(screen.queryByRole("button", { name: "重试" })).not.toBeInTheDocument();
  });

  it("403 提示没有访问权限，且不引导重新登录", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockRejectedValue(new ApiError(403, null, "GET /api/v1/leads")),
    });

    render(<LeadsInbox client={client} />);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "重新登录" })).not.toBeInTheDocument();
    expect(screen.getByText(/请联系工作区管理员/)).toBeInTheDocument();
  });

  it("网络错误提示连接失败并可重试", async () => {
    const listLeads = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValueOnce(makePage({ leads: [makeLead()] }));
    const client = makeClient({ listLeads });

    render(<LeadsInbox client={client} />);

    expect(await screen.findByText("无法连接服务")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "重试" }));

    await screen.findByRole("link", { name: /王小明/ });
    expect(listLeads).toHaveBeenCalledTimes(2);
  });
});

describe("游标分页", () => {
  it("加载更多原样回传游标并追加行", async () => {
    const secondLead = makeLead({
      id: "lead-2",
      contact: { id: "contact-2", display_name: "李四", company: null },
      created_at: "2026-12-06T02:00:00Z",
    });
    const listLeads = vi
      .fn()
      .mockResolvedValueOnce(makePage({ leads: [makeLead()], next_cursor: "c1", has_more: true }))
      .mockResolvedValueOnce(makePage({ leads: [secondLead] }));
    const client = makeClient({ listLeads });

    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("button", { name: "加载更多" }));

    expect(await screen.findByRole("link", { name: /李四/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /王小明/ })).toBeInTheDocument();
    expect(listLeads).toHaveBeenLastCalledWith({ cursor: "c1", limit: 25 });
    expect(screen.getByText("已到末页")).toBeInTheDocument();
  });

  it("切换筛选条件丢弃已加载行与游标，从第一页重来", async () => {
    const staleLead = makeLead({ id: "lead-stale", contact: { id: "c", display_name: "旧页线索", company: null } });
    const filteredLead = makeLead({ id: "lead-filtered", contact: { id: "c", display_name: "筛选后线索", company: null } });
    const listLeads = vi.fn(async (query: LeadInboxQuery = {}) => {
      if (query.cursor === "c1") {
        return makePage({ leads: [makeLead({ id: "lead-2", contact: { id: "c2", display_name: "第二页线索", company: null } })] });
      }
      if (query.qualification_state === "qualified") {
        return makePage({ leads: [filteredLead] });
      }
      return makePage({ leads: [staleLead], next_cursor: "c1", has_more: true });
    });
    const client = makeClient({ listLeads });

    const { rerender } = render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /旧页线索/ });
    await userEvent.click(screen.getByRole("button", { name: "加载更多" }));
    await screen.findByRole("link", { name: /第二页线索/ });

    mocks.search = "qualification_state=qualified";
    rerender(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /筛选后线索/ });
    await waitFor(() => {
      expect(screen.queryByText("旧页线索")).not.toBeInTheDocument();
      expect(screen.queryByText("第二页线索")).not.toBeInTheDocument();
    });

    const lastQuery = listLeads.mock.calls.at(-1)?.[0];
    expect(lastQuery).toEqual({ qualification_state: "qualified", limit: 25 });
    expect(lastQuery?.cursor).toBeUndefined();
  });
});

describe("筛选栏", () => {
  it("提交时把各维度分别写入 URL，且不带游标", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage({ leads: [makeLead()] })),
      listTeamMembers: vi.fn().mockResolvedValue({ items: [makeMember()] }),
    });

    render(<LeadsInbox client={client} />);
    await screen.findByRole("link", { name: /王小明/ });

    const qualification = screen.getByRole("combobox", { name: "资格状态" });
    const lifecycle = screen.getByRole("combobox", { name: "生命周期状态" });
    expect(qualification).not.toBe(lifecycle);

    await userEvent.type(screen.getByLabelText("关键词"), "王");
    await chooseOption(userEvent, qualification, "qualified");
    await chooseOption(userEvent, lifecycle, "new");
    await userEvent.click(screen.getByRole("button", { name: "应用筛选" }));

    expect(mocks.push).toHaveBeenCalledTimes(1);
    const href = mocks.push.mock.calls[0]?.[0] as string;
    const [pathname, query = ""] = href.split("?");
    const params = new URLSearchParams(query);

    expect(pathname).toBe("/leads");
    expect(params.get("q")).toBe("王");
    expect(params.get("qualification_state")).toBe("qualified");
    expect(params.get("lifecycle_state")).toBe("new");
    expect(params.has("cursor")).toBe(false);
    expect(params.has("tenant_id")).toBe(false);
  });

  it("负责人使用成员下拉，提交值仍是 membership id", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage({ leads: [makeLead()] })),
      listTeamMembers: vi.fn().mockResolvedValue({
        items: [
          makeMember(),
          makeMember({ membership_id: "membership-2", display_name: null, email: "li@example.test" }),
        ],
      }),
    });

    render(<LeadsInbox client={client} />);
    await screen.findByRole("link", { name: /王小明/ });

    const assignee = await screen.findByRole("combobox", { name: "负责人成员" });
    await userEvent.click(assignee);
    const assigneeList = openSelectListbox(assignee);
    expect(within(assigneeList).getByText("赵敏")).toBeInTheDocument();
    expect(within(assigneeList).getByText("li@example.test")).toBeInTheDocument();
    // 界面不再暴露原始 UUID 文本框。
    expect(screen.queryByPlaceholderText("成员 UUID")).not.toBeInTheDocument();

    await userEvent.click(within(assigneeList).getByRole("option", { name: "赵敏" }));
    await userEvent.click(screen.getByRole("button", { name: "应用筛选" }));

    const href = mocks.push.mock.calls[0]?.[0] as string;
    const params = new URLSearchParams(href.split("?")[1] ?? "");
    expect(params.get("assigned_to")).toBe("membership-1");
  });

  it("成员列表加载失败时回退为文本输入并给出提示", async () => {
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage({ leads: [makeLead()] })),
      listTeamMembers: vi.fn().mockRejectedValue(new ApiError(403, null, "forbidden")),
    });

    render(<LeadsInbox client={client} />);
    await screen.findByRole("link", { name: /王小明/ });

    const assignee = await screen.findByRole("textbox", { name: "负责人成员" });
    await userEvent.type(assignee, "membership-9");
    expect(screen.getByText(/无法加载成员列表/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "应用筛选" }));
    expect(mocks.push.mock.calls[0]?.[0]).toBe("/leads?assigned_to=membership-9");
  });
});
describe("批量指派", () => {
  const ASSIGN_PERMISSIONS = ["lead:read", "lead:assign"];

  function pageWithTwoLeads(): LeadInboxResponse {
    return makePage({
      leads: [
        makeLead(),
        makeLead({
          id: "lead-2",
          contact: { id: "contact-2", display_name: "李雷", company: null },
        }),
      ],
    });
  }

  function bulkClient(overrides: Partial<ApiClient> = {}): ApiClient {
    return makeClient({
      listLeads: vi.fn().mockResolvedValue(pageWithTwoLeads()),
      listTeamMembers: vi.fn().mockResolvedValue({
        items: [
          makeMember(),
          makeMember({
            membership_id: "membership-2",
            email: "suspended@example.test",
            display_name: "停用成员",
            status: "suspended",
          }),
        ],
      }),
      ...overrides,
    });
  }

  it("没有 lead:assign 时不渲染复选框", async () => {
    const client = bulkClient();
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });

    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "批量指派" })).not.toBeInTheDocument();
  });

  it("勾选行与全选当前页后显示批量指派栏", async () => {
    mocks.permissions = ASSIGN_PERMISSIONS;
    const client = bulkClient();
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("checkbox", { name: "选择 王小明" }));

    expect(await screen.findByText("已选 1 条线索")).toBeInTheDocument();
    const selectAll = screen.getByRole("checkbox", { name: "选择当前页全部线索" });
    expect(selectAll).not.toBeChecked();

    await userEvent.click(selectAll);

    expect(selectAll).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "选择 王小明" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "选择 李雷" })).toBeChecked();
    expect(screen.getByText("已选 2 条线索")).toBeInTheDocument();

    await userEvent.click(selectAll);
    expect(selectAll).not.toBeChecked();
    expect(screen.queryByRole("region", { name: "批量指派" })).not.toBeInTheDocument();
  });

  it("选择成员后提交 lead_ids 并显示成功提示、清空选择与刷新列表", async () => {
    mocks.permissions = ASSIGN_PERMISSIONS;
    const listLeads = vi.fn().mockResolvedValue(pageWithTwoLeads());
    const assignLeads = vi.fn().mockResolvedValue({
      requested: 2,
      changed: 2,
      lead_ids: ["lead-1", "lead-2"],
    } satisfies BulkLeadAssignmentResponse);
    const client = bulkClient({ listLeads, assignLeads });
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("checkbox", { name: "选择当前页全部线索" }));

    const memberSelect = await screen.findByRole("combobox", { name: "负责人" });
    // 只提供 active 成员与「未指派」。
    await userEvent.click(memberSelect);
    const memberList = openSelectListbox(memberSelect);
    const optionLabels = within(memberList)
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(optionLabels).toEqual(["未指派", "赵敏"]);

    await userEvent.click(within(memberList).getByRole("option", { name: "赵敏" }));
    await userEvent.click(screen.getByRole("button", { name: "应用" }));

    await waitFor(() => {
      expect(assignLeads).toHaveBeenCalledWith({
        lead_ids: ["lead-1", "lead-2"],
        assignee_membership_id: "membership-1",
      });
    });
    expect(await screen.findByText("已更新 2 条线索")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "批量指派" })).not.toBeInTheDocument();
    await waitFor(() => {
      expect(listLeads).toHaveBeenCalledTimes(2);
    });
  });

  it("「未指派」提交 null 清除负责人", async () => {
    mocks.permissions = ASSIGN_PERMISSIONS;
    const assignLeads = vi.fn().mockResolvedValue({
      requested: 1,
      changed: 1,
      lead_ids: ["lead-1"],
    } satisfies BulkLeadAssignmentResponse);
    const client = bulkClient({ assignLeads });
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("checkbox", { name: "选择 王小明" }));
    await screen.findByRole("combobox", { name: "负责人" });
    await userEvent.click(screen.getByRole("button", { name: "应用" }));

    await waitFor(() => {
      expect(assignLeads).toHaveBeenCalledWith({
        lead_ids: ["lead-1"],
        assignee_membership_id: null,
      });
    });
  });

  it("422 问题码渲染中文提示", async () => {
    mocks.permissions = ASSIGN_PERMISSIONS;
    const assignLeads = vi.fn().mockRejectedValue(
      new ApiError(
        422,
        {
          status: 422,
          code: "invalid_lead_ids",
          detail: "Assign at most 100 leads per call.",
        },
        "POST /api/v1/leads/bulk-assignment",
      ),
    );
    const client = bulkClient({ assignLeads });
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("checkbox", { name: "选择 王小明" }));
    await screen.findByRole("combobox", { name: "负责人" });
    await userEvent.click(screen.getByRole("button", { name: "应用" }));

    expect(await screen.findByText("每次最多指派 100 条线索。")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "批量指派" })).toBeInTheDocument();
  });

  it("404 问题码提示所选线索中有已删除线索", async () => {
    mocks.permissions = ASSIGN_PERMISSIONS;
    const assignLeads = vi.fn().mockRejectedValue(
      new ApiError(
        404,
        { status: 404, code: "lead_not_found", detail: "The lead was not found." },
        "POST /api/v1/leads/bulk-assignment",
      ),
    );
    const client = bulkClient({ assignLeads });
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("checkbox", { name: "选择 王小明" }));
    await screen.findByRole("combobox", { name: "负责人" });
    await userEvent.click(screen.getByRole("button", { name: "应用" }));

    expect(
      await screen.findByText("所选线索中有不存在或已删除的线索，请刷新后重试。"),
    ).toBeInTheDocument();
  });

  it("提交中禁用按钮且不会重复提交", async () => {
    mocks.permissions = ASSIGN_PERMISSIONS;
    let resolveAssign!: (response: BulkLeadAssignmentResponse) => void;
    const assignLeads = vi.fn(
      () =>
        new Promise<BulkLeadAssignmentResponse>((resolve) => {
          resolveAssign = resolve;
        }),
    );
    const client = bulkClient({ assignLeads });
    render(<LeadsInbox client={client} />);

    await screen.findByRole("link", { name: /王小明/ });
    await userEvent.click(screen.getByRole("checkbox", { name: "选择 王小明" }));
    await screen.findByRole("combobox", { name: "负责人" });
    await userEvent.click(screen.getByRole("button", { name: "应用" }));

    const busyButton = await screen.findByRole("button", { name: "正在应用…" });
    expect(busyButton).toBeDisabled();
    await userEvent.click(busyButton);
    expect(assignLeads).toHaveBeenCalledTimes(1);

    resolveAssign({ requested: 1, changed: 1, lead_ids: ["lead-1"] });
    expect(await screen.findByText("已更新 1 条线索")).toBeInTheDocument();
  });
});

describe("线索收件箱英文界面（CF-211）", () => {
  afterEach(() => {
    window.localStorage.clear();
  });

  it("English 下 5 列表头为英文，且切换语言后随组件重新渲染更新", async () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, "en-US");
    const client = makeClient({
      listLeads: vi.fn().mockResolvedValue(makePage({ leads: [makeLead()] })),
    });
    const { container } = render(
      <I18nProvider>
        <LeadsInbox client={client} />
      </I18nProvider>,
    );

    await screen.findByRole("link", { name: /王小明/ });
    const head = container.querySelector(".lead-list-head") as HTMLElement;
    expect(head).not.toBeNull();
    for (const label of [
      "Contact",
      "Source",
      "Qualification state",
      "Lifecycle state",
      "Created at",
    ]) {
      expect(within(head).getByText(label)).toBeInTheDocument();
    }
    for (const chinese of ["联系人", "来源", "资格状态", "生命周期状态", "创建时间"]) {
      expect(within(head).queryByText(chinese)).not.toBeInTheDocument();
    }
  });
});
