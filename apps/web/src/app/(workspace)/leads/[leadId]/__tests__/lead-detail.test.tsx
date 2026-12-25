import {
  ApiError,
  NetworkError,
  type ApiClient,
  type LeadActivityResponse,
  type LeadDetailResponse,
} from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ replace: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/leads/lead-1",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: [] }),
}));

import { LeadDetailView } from "../lead-detail-view";

function makeDetail(
  overrides: Partial<LeadDetailResponse> = {},
): LeadDetailResponse {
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
    latest_extraction: {
      id: "extraction-1",
      version: 3,
      request_id: "request-1",
      provider: "openai",
      model_id: "gpt-5-mini",
      prompt_version: "prompt-2.1",
      schema_version: "schema-1",
      summary_strategy_version: "summary-1",
      extraction: { budget: "12000 USD" },
      summary: "客户有意向采购企业版。",
      latency_ms: 820,
      input_tokens: 400,
      output_tokens: 90,
      created_at: "2026-12-07T02:10:00Z",
    },
    latest_routing: {
      id: "routing-1",
      extraction_result_id: "extraction-1",
      policy_version: "policy-1",
      routing_version: "routing-1",
      outcome: "needs_review",
      reasons: [
        {
          code: "low_confidence_field",
          detail: "预算字段置信度不足",
          field: "budget",
          confidence: 0.42,
          threshold: 0.6,
        },
      ],
      created_at: "2026-12-07T02:11:00Z",
    },
    latest_review: {
      id: "review-1",
      routing_decision_id: "routing-1",
      actor_membership_id: "membership-7",
      original_outcome: "needs_review",
      outcome: "qualified",
      reason: "人工确认预算有效",
      created_at: "2026-12-07T02:30:00Z",
    },
    crm_write: {
      id: "crm-1",
      provider: "hubspot",
      operation_type: "upsert_contact",
      state: "confirmed",
      attempt_count: 1,
      last_error_code: null,
      last_error_class: null,
      external_id: "hs-99",
      created_at: "2026-12-07T02:20:00Z",
      updated_at: "2026-12-07T02:21:00Z",
      submitted_at: "2026-12-07T02:20:30Z",
    },
    ...overrides,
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
        payload_metadata: { source: "website" },
        occurred_at: "2026-12-07T02:00:00Z",
      },
    ],
    next_cursor: null,
    has_more: false,
    ...overrides,
  };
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
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

beforeEach(() => {
  mocks.replace.mockReset();
});

describe("线索详情渲染", () => {
  it("分开展示资格状态、自动路由与人工复核及各自来源", async () => {
    const client = makeClient();
    render(<LeadDetailView leadId="lead-1" client={client} />);

    expect(await screen.findByText("王小明")).toBeInTheDocument();
    expect(screen.getByText("ACME")).toBeInTheDocument();
    expect(screen.getByText("资格状态：需要复核")).toBeInTheDocument();
    expect(screen.getByText("生命周期：新线索")).toBeInTheDocument();

    // 抽取证据：版本、模型、摘要与字段。
    expect(screen.getByText("版本 v3")).toBeInTheDocument();
    expect(screen.getByText("gpt-5-mini")).toBeInTheDocument();
    expect(screen.getByText("客户有意向采购企业版。")).toBeInTheDocument();
    expect(screen.getByText("12000 USD")).toBeInTheDocument();

    // 自动判定区块（复核区块的「原始自动判定」也会出现同一文案）。
    expect(screen.getAllByText("自动判定：转人工复核").length).toBeGreaterThan(0);
    expect(screen.getByText("policy-1")).toBeInTheDocument();
    expect(screen.getByText("预算字段置信度不足")).toBeInTheDocument();
    expect(screen.getByText("字段 budget · 置信度 0.42 · 阈值 0.60")).toBeInTheDocument();

    // 人工复核区块：复核人、原始判定与理由。
    expect(screen.getByText("membership-7")).toBeInTheDocument();
    expect(screen.getByText("人工确认预算有效")).toBeInTheDocument();
    expect(screen.getAllByText("人工复核：确认").length).toBeGreaterThan(0);

    // CRM 写入状态。
    expect(screen.getByText("已确认")).toBeInTheDocument();
    expect(screen.getByText("hs-99")).toBeInTheDocument();

    // 活动时间线。
    expect(await screen.findByText("线索创建")).toBeInTheDocument();
    expect(screen.getByText("线索由网站表单创建")).toBeInTheDocument();
  });

  it("四张状态卡位于同一 4 列状态网格内并保持顺序（CF-211）", async () => {
    const client = makeClient();
    const { container } = render(<LeadDetailView leadId="lead-1" client={client} />);
    await screen.findByText("王小明");

    const grid = container.querySelector(".detail-grid.detail-grid-status") as HTMLElement;
    expect(grid).not.toBeNull();
    // 概览仍占满整行，不参与状态卡计数。
    expect(grid.querySelector(":scope > .detail-span-full")).not.toBeNull();
    const cards = Array.from(grid.querySelectorAll(":scope > .detail-card"));
    expect(cards).toHaveLength(4);
    expect(cards.map((card) => card.querySelector("h2")?.textContent)).toEqual([
      "最新抽取结果",
      "最新路由判定",
      "最新人工复核",
      "CRM 写入状态",
    ]);
  });

  it("四个可选区块为 null 时显示暂无而不是伪造内容", async () => {
    const client = makeClient({
      getLead: vi.fn(async () =>
        makeDetail({
          latest_extraction: null,
          latest_routing: null,
          latest_review: null,
          crm_write: null,
        }),
      ),
      listLeadActivity: vi.fn(async () =>
        makeActivity({ events: [], next_cursor: null, has_more: false }),
      ),
    });

    render(<LeadDetailView leadId="lead-1" client={client} />);

    expect(await screen.findByTestId("empty-extraction")).toHaveTextContent("暂无");
    expect(screen.getByTestId("empty-routing")).toHaveTextContent("暂无");
    expect(screen.getByTestId("empty-review")).toHaveTextContent("暂无");
    expect(screen.getByTestId("empty-crm")).toHaveTextContent("暂无");
    expect(await screen.findByText("暂无活动记录")).toBeInTheDocument();
  });
});

describe("活动时间线分页", () => {
  it("加载更多原样回传游标并追加去重后的事件", async () => {
    const listLeadActivity = vi
      .fn()
      .mockResolvedValueOnce(
        makeActivity({ next_cursor: "cursor-2", has_more: true }),
      )
      .mockResolvedValueOnce(
        makeActivity({
          next_cursor: null,
          has_more: false,
          events: [
            {
              id: "event-1",
              activity_type: "created",
              actor_type: "system",
              actor_id: null,
              summary: "重复事件不应再次出现",
              payload_metadata: null,
              occurred_at: "2026-12-07T02:00:00Z",
            },
            {
              id: "event-2",
              activity_type: "qualification_changed",
              actor_type: "ai",
              actor_id: null,
              summary: "资格状态变为需要复核",
              payload_metadata: null,
              occurred_at: "2026-12-07T02:10:00Z",
            },
          ],
        }),
      );
    const client = makeClient({ listLeadActivity });

    render(<LeadDetailView leadId="lead-1" client={client} />);

    const button = await screen.findByRole("button", { name: "加载更多" });
    await userEvent.click(button);

    expect(await screen.findByText("资格状态变为需要复核")).toBeInTheDocument();
    expect(listLeadActivity).toHaveBeenLastCalledWith("lead-1", {
      cursor: "cursor-2",
    });
    expect(screen.queryByText("重复事件不应再次出现")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "加载更多" })).not.toBeInTheDocument(),
    );
  });
});

describe("错误态", () => {
  it("404 显示线索不存在或无权访问", async () => {
    const client = makeClient({
      getLead: vi.fn(async () => {
        throw new ApiError(404, { code: "lead_not_found" }, "GET /leads/lead-1");
      }),
    });

    render(<LeadDetailView leadId="lead-1" client={client} />);

    expect(await screen.findByText("线索不存在或无权访问")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回线索收件箱" })).toHaveAttribute(
      "href",
      "/leads",
    );
  });

  it("403 显示无权限且不引导重新登录", async () => {
    const client = makeClient({
      getLead: vi.fn(async () => {
        throw new ApiError(403, { code: "permission_denied" }, "GET /leads/lead-1");
      }),
    });

    render(<LeadDetailView leadId="lead-1" client={client} />);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "重新登录" })).not.toBeInTheDocument();
  });

  it("401 跳转登录页并显示会话失效提示", async () => {
    const client = makeClient({
      getLead: vi.fn(async () => {
        throw new ApiError(401, null, "GET /leads/lead-1");
      }),
    });

    render(<LeadDetailView leadId="lead-1" client={client} />);

    expect(await screen.findByText("登录已过期")).toBeInTheDocument();
    await waitFor(() => expect(mocks.replace).toHaveBeenCalledWith("/login"));
  });

  it("网络错误提供重试", async () => {
    const getLead = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValueOnce(makeDetail());
    const client = makeClient({ getLead });

    render(<LeadDetailView leadId="lead-1" client={client} />);

    expect(await screen.findByText("无法连接服务")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "重试" }));
    expect(await screen.findByText("王小明")).toBeInTheDocument();
  });
});
