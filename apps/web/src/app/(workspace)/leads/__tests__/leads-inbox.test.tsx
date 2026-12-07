import {
  ApiError,
  NetworkError,
  type ApiClient,
  type LeadInboxItem,
  type LeadInboxQuery,
  type LeadInboxResponse,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  search: "",
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push, replace: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(mocks.search),
  usePathname: () => "/leads",
}));

import { LeadsInbox } from "../leads-inbox";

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
});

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
    });

    render(<LeadsInbox client={client} />);
    await screen.findByRole("link", { name: /王小明/ });

    const qualification = screen.getByLabelText("资格状态");
    const lifecycle = screen.getByLabelText("生命周期状态");
    expect(qualification).not.toBe(lifecycle);

    await userEvent.type(screen.getByLabelText("关键词"), "王");
    await userEvent.selectOptions(qualification, "qualified");
    await userEvent.type(lifecycle, "new");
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
});