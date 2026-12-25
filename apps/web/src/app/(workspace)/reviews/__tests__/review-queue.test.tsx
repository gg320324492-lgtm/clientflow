import {
  ApiError,
  NetworkError,
  type ApiClient,
  type ReviewQueueItem,
  type ReviewQueueResponse,
  type ReviewResolutionRecord,
} from "@clientflow/api-client";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  search: "",
  permissions: ["review:read", "review:resolve"] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push, replace: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(mocks.search),
  usePathname: () => "/reviews",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { ReviewQueue } from "../review-queue";
import { chooseOption } from "@/test-utils/__tests__/select";

function makeItem(overrides: Partial<ReviewQueueItem> = {}): ReviewQueueItem {
  return {
    routing_decision_id: "decision-1",
    lead_id: "lead-1",
    source: "website",
    outcome: "needs_review",
    reasons: [
      {
        code: "low_confidence_field",
        rule_id: "min_overall_confidence",
        detail: "整体置信度低于阈值",
        confidence: 0.42,
        threshold: 0.6,
      },
    ],
    matched_rule_ids: ["min_overall_confidence"],
    extraction_summary: "联系人询问企业版报价",
    policy_version: "qualification_policy.v1",
    routing_version: "routing_policy.v1",
    entered_at: "2026-12-07T02:00:00Z",
    ...overrides,
  };
}

function makePage(overrides: Partial<ReviewQueueResponse> = {}): ReviewQueueResponse {
  return { items: [], total: 0, limit: 25, offset: 0, ...overrides };
}

function makeRecord(overrides: Partial<ReviewResolutionRecord> = {}): ReviewResolutionRecord {
  return {
    id: "resolution-1",
    lead_id: "lead-1",
    routing_decision_id: "decision-1",
    actor_membership_id: "membership-1",
    original_outcome: "needs_review",
    outcome: "qualified",
    reason: "确认符合企业版资格",
    created_at: "2026-12-07T03:00:00Z",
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
    listReviewQueue: vi.fn(),
    overrideReview: vi.fn(),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

function renderQueue(client: ApiClient) {
  return render(<ReviewQueue client={client} />);
}

async function expandFirstItem() {
  await userEvent.click(screen.getByRole("button", { name: "查看判定理由与复核" }));
}

async function fillOverride(outcome = "qualified", reason = "确认符合企业版资格") {
  await chooseOption(
    userEvent,
    screen.getByRole("combobox", { name: /复核结论/ }),
    outcome,
  );
  await userEvent.type(screen.getByLabelText(/复核理由/), reason);
}

beforeEach(() => {
  mocks.search = "";
  mocks.push.mockReset();
  mocks.permissions = ["review:read", "review:resolve"];
});

describe("复核队列渲染", () => {
  it("展示条目字段、线索链接与命中规则，并可展开判定理由", async () => {
    const listReviewQueue = vi
      .fn()
      .mockResolvedValue(makePage({ items: [makeItem()], total: 1 }));
    const client = makeClient({ listReviewQueue });

    renderQueue(client);

    const leadLink = await screen.findByRole("link", { name: "线索 lead-1" });
    expect(leadLink).toHaveAttribute("href", "/leads/lead-1");
    expect(screen.getByText("联系人询问企业版报价")).toBeInTheDocument();
    expect(screen.getByText("qualification_policy.v1")).toBeInTheDocument();
    expect(screen.getByText("routing_policy.v1")).toBeInTheDocument();
    expect(screen.getByText("decision-1")).toBeInTheDocument();
    expect(screen.getByText("website", { exact: false })).toBeInTheDocument();
    expect(screen.getAllByText("min_overall_confidence").length).toBeGreaterThan(0);
    expect(screen.getByText(/第 1–1 条/)).toBeInTheDocument();
    expect(listReviewQueue).toHaveBeenCalledWith({ limit: 25, offset: 0 });

    await expandFirstItem();

    expect(screen.getByText("low_confidence_field")).toBeInTheDocument();
    expect(screen.getByText("整体置信度低于阈值")).toBeInTheDocument();
    expect(screen.getByText("0.42")).toBeInTheDocument();
    expect(screen.getByText("0.6")).toBeInTheDocument();
  });

  it("队列为空时显示明确空态", async () => {
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage()),
    });

    renderQueue(client);

    expect(await screen.findByText("复核队列为空")).toBeInTheDocument();
    expect(
      screen.getByText(/当前没有需要人工判断的线索/),
    ).toBeInTheDocument();
  });

  it("按 URL 中的来源与偏移请求，并提供翻页", async () => {
    mocks.search = "source=website&offset=25";
    const listReviewQueue = vi
      .fn()
      .mockResolvedValue(
        makePage({ items: [makeItem()], total: 60, limit: 25, offset: 25 }),
      );
    const client = makeClient({ listReviewQueue });

    renderQueue(client);

    await screen.findByRole("link", { name: "线索 lead-1" });
    expect(listReviewQueue).toHaveBeenCalledWith({
      limit: 25,
      offset: 25,
      source: "website",
    });
    expect(screen.getByText(/第 26–26 条/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "下一页" }));
    expect(mocks.push).toHaveBeenLastCalledWith("/reviews?source=website&offset=50");

    await userEvent.click(screen.getByRole("button", { name: "上一页" }));
    expect(mocks.push).toHaveBeenLastCalledWith("/reviews?source=website");
  });

  it("只有查看权限时不渲染覆盖表单", async () => {
    mocks.permissions = ["review:read"];
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage({ items: [makeItem()], total: 1 })),
    });

    renderQueue(client);
    await screen.findByRole("link", { name: "线索 lead-1" });
    await expandFirstItem();

    expect(
      screen.getAllByText(/当前角色只有查看权限/).length,
    ).toBeGreaterThan(0);
    expect(
      screen.queryByRole("button", { name: "记录复核结论" }),
    ).not.toBeInTheDocument();
  });
});

describe("人工复核校验", () => {
  it("未选结论且理由为空时阻止提交", async () => {
    const overrideReview = vi.fn();
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage({ items: [makeItem()], total: 1 })),
      overrideReview,
    });

    renderQueue(client);
    await screen.findByRole("link", { name: "线索 lead-1" });
    await expandFirstItem();
    await userEvent.click(screen.getByRole("button", { name: "记录复核结论" }));

    expect(await screen.findByText("请选择复核结论。")).toBeInTheDocument();
    expect(screen.getByText("请填写复核理由。")).toBeInTheDocument();
    expect(overrideReview).not.toHaveBeenCalled();
  });

  it("纯空白理由仍视为未填写", async () => {
    const overrideReview = vi.fn();
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage({ items: [makeItem()], total: 1 })),
      overrideReview,
    });

    renderQueue(client);
    await screen.findByRole("link", { name: "线索 lead-1" });
    await expandFirstItem();
    await chooseOption(
      userEvent,
      screen.getByRole("combobox", { name: /复核结论/ }),
      "not_qualified",
    );
    await userEvent.type(screen.getByLabelText(/复核理由/), "   ");
    await userEvent.click(screen.getByRole("button", { name: "记录复核结论" }));

    expect(await screen.findByText("请填写复核理由。")).toBeInTheDocument();
    expect(overrideReview).not.toHaveBeenCalled();
  });
});

describe("人工复核提交", () => {
  it("提交成功、从队列移除并给出反馈", async () => {
    const overrideReview = vi.fn().mockResolvedValue(makeRecord());
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage({ items: [makeItem()], total: 1 })),
      overrideReview,
    });

    renderQueue(client);
    await screen.findByRole("link", { name: "线索 lead-1" });
    await expandFirstItem();
    await fillOverride();
    await userEvent.click(screen.getByRole("button", { name: "记录复核结论" }));

    expect(
      await screen.findByText("已记录复核结论：判定合格"),
    ).toBeInTheDocument();
    expect(overrideReview).toHaveBeenCalledWith("decision-1", {
      outcome: "qualified",
      reason: "确认符合企业版资格",
    });
    expect(screen.queryByRole("link", { name: "线索 lead-1" })).not.toBeInTheDocument();
    expect(screen.getByText(/已从队列移除/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "lead-1" })).toHaveAttribute(
      "href",
      "/leads/lead-1",
    );
  });

  it.each([
    ["duplicate_review_resolution", "该路由决策已被覆盖，不能重复覆盖。"],
    ["review_target_not_actionable", "该路由决策不在待复核状态。"],
  ])("后端 409（%s）如实展示 code 与 detail", async (code, detail) => {
    const overrideReview = vi
      .fn()
      .mockRejectedValue(
        new ApiError(409, { status: 409, code, detail }, "POST /api/v1/reviews/decision-1/override"),
      );
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage({ items: [makeItem()], total: 1 })),
      overrideReview,
    });

    renderQueue(client);
    await screen.findByRole("link", { name: "线索 lead-1" });
    await expandFirstItem();
    await fillOverride();
    await userEvent.click(screen.getByRole("button", { name: "记录复核结论" }));

    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(screen.getByText(code)).toBeInTheDocument();
    // 失败时条目保留在队列里，允许用户修正后重试。
    expect(screen.getByRole("link", { name: "线索 lead-1" })).toBeInTheDocument();
  });

  it("后端 403（前端误显示按钮时）展示无权限，不吞错", async () => {
    const overrideReview = vi
      .fn()
      .mockRejectedValue(
        new ApiError(
          403,
          { status: 403, code: "permission_denied", detail: "缺少 review:resolve 权限。" },
          "POST /api/v1/reviews/decision-1/override",
        ),
      );
    const client = makeClient({
      listReviewQueue: vi.fn().mockResolvedValue(makePage({ items: [makeItem()], total: 1 })),
      overrideReview,
    });

    renderQueue(client);
    await screen.findByRole("link", { name: "线索 lead-1" });
    await expandFirstItem();
    await fillOverride();
    await userEvent.click(screen.getByRole("button", { name: "记录复核结论" }));

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(screen.getByText("permission_denied")).toBeInTheDocument();
    expect(screen.getByText(/缺少 review:resolve 权限/)).toBeInTheDocument();
  });
});

describe("队列请求错误", () => {
  it("403 显示无权限提示", async () => {
    const client = makeClient({
      listReviewQueue: vi
        .fn()
        .mockRejectedValue(
          new ApiError(
            403,
            { status: 403, code: "permission_denied", detail: "缺少 review:read 权限。" },
            "GET /api/v1/reviews/queue",
          ),
        ),
    });

    renderQueue(client);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(screen.getByText(/当前工作区角色无权查看此内容/)).toBeInTheDocument();
    expect(screen.getByText(/请联系工作区管理员/)).toBeInTheDocument();
  });

  it("401 引导重新登录", async () => {
    const client = makeClient({
      listReviewQueue: vi
        .fn()
        .mockRejectedValue(
          new ApiError(401, { status: 401, detail: "会话已过期。" }, "GET /api/v1/reviews/queue"),
        ),
    });

    renderQueue(client);

    expect(await screen.findByText("登录已过期")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "重新登录" })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  it("网络错误提供重试", async () => {
    const listReviewQueue = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValueOnce(makePage({ items: [makeItem()], total: 1 }));
    const client = makeClient({ listReviewQueue });

    renderQueue(client);

    const retry = await screen.findByRole("button", { name: "重试" });
    await userEvent.click(retry);

    expect(await screen.findByRole("link", { name: "线索 lead-1" })).toBeInTheDocument();
    expect(listReviewQueue).toHaveBeenCalledTimes(2);
  });
});