import {
  ApiError,
  NetworkError,
  type ActivityFeedPage,
  type ApiClient,
  type RunActivitySummary,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
  search: "",
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push, replace: mocks.replace, refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(mocks.search),
  usePathname: () => "/activity",
}));

import { ActivityFeed } from "../activity-feed";
import { chooseOption } from "@/test-utils/__tests__/select";

function makeRun(overrides: Partial<RunActivitySummary> = {}): RunActivitySummary {
  return {
    id: "run-1",
    workflow_id: "workflow-1",
    workflow_version_id: "version-1",
    lead_id: "lead-1",
    state: "succeeded",
    trigger: "event",
    correlation_id: "correlation-1",
    request_id: "request-1",
    started_at: "2026-12-07T02:00:00Z",
    finished_at: "2026-12-07T02:00:30Z",
    created_at: "2026-12-07T01:59:00Z",
    ...overrides,
  };
}

function makePage(overrides: Partial<ActivityFeedPage> = {}): ActivityFeedPage {
  return { items: [], next_cursor: null, ...overrides };
}

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    listActivityRuns: vi.fn(),
    getRunActivity: vi.fn(),
    previewRetry: vi.fn(),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

beforeEach(() => {
  mocks.search = "";
  mocks.push.mockReset();
  mocks.replace.mockReset();
});

describe("活动列表", () => {
  it("渲染运行状态、来源、时间、错误码占位与详情链接", async () => {
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(
        makePage({
          items: [
            makeRun(),
            makeRun({ id: "run-2", state: "permanently_failed", trigger: "manual" }),
          ],
        }),
      ),
    });

    render(<ActivityFeed client={client} />);

    const first = await screen.findByRole("link", { name: /run-1/ });
    expect(first).toHaveAttribute("href", "/activity/runs/run-1");
    // 状态下拉框也包含同名选项，因此按列表范围内的文本断言。
    const list = screen.getByRole("list");
    expect(within(list).getByText("已成功")).toBeInTheDocument();
    expect(within(list).getByText("事件触发")).toBeInTheDocument();
    // 没有错误码时不渲染「错误码 —」占位。
    expect(within(list).queryByText("错误码")).not.toBeInTheDocument();
    expect(within(list).queryByText("—")).not.toBeInTheDocument();
    expect(within(list).getByText("永久失败")).toBeInTheDocument();
    expect(within(list).getByText("人工触发")).toBeInTheDocument();
    expect(screen.getByText(/已加载 2 条/)).toBeInTheDocument();
  });

  it("UUID 缩略显示，有错误码时在元数据网格中展示", async () => {
    const run = makeRun({
      id: "12345678-90ab-cdef-1234-567890abcdef",
      workflow_id: "abcdefgh-1111-2222-3333-444455556666",
      lead_id: "99887766-aaaa-bbbb-cccc-ddddeeeeffff",
      state: "permanently_failed",
      error_code: "provider_timeout",
    });
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(makePage({ items: [run] })),
    });

    render(<ActivityFeed client={client} />);

    const link = await screen.findByRole("link", { name: /12345678/ });
    expect(link).toHaveAttribute("href", "/activity/runs/12345678-90ab-cdef-1234-567890abcdef");
    // CF-211：卡片内容不再是链接的子节点；覆盖式链接只承担跳转，卡片文字在 li 内。
    const card = link.closest(".activity-run-item") as HTMLElement;
    expect(card).not.toBeNull();
    expect(within(card).getByText("12345678…")).toBeInTheDocument();
    expect(within(card).queryByText("12345678-90ab-cdef-1234-567890abcdef")).not.toBeInTheDocument();
    expect(within(card).getByText("错误码")).toBeInTheDocument();
    expect(within(card).getByText("provider_timeout")).toBeInTheDocument();
    expect(within(card).getByTitle("12345678-90ab-cdef-1234-567890abcdef")).toBeInTheDocument();
  });

  it("每个 ID 的复制按钮紧挨各自的值（CF-211）", async () => {
    const run = makeRun({
      id: "12345678-90ab-cdef-1234-567890abcdef",
      workflow_id: "abcdefgh-1111-2222-3333-444455556666",
      lead_id: "99887766-aaaa-bbbb-cccc-ddddeeeeffff",
    });
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(makePage({ items: [run] })),
    });

    render(<ActivityFeed client={client} />);

    const card = (await screen.findByRole("link", { name: /12345678/ })).closest(
      ".activity-run-item",
    ) as HTMLElement;
    const workflowItem = within(card)
      .getByTitle("abcdefgh-1111-2222-3333-444455556666")
      .closest(".activity-run-meta-item") as HTMLElement;
    const leadItem = within(card)
      .getByTitle("99887766-aaaa-bbbb-cccc-ddddeeeeffff")
      .closest(".activity-run-meta-item") as HTMLElement;
    const runItem = within(card)
      .getByTitle("12345678-90ab-cdef-1234-567890abcdef")
      .closest(".activity-run-meta-item") as HTMLElement;

    expect(within(workflowItem).getByRole("button", { name: "复制 工作流" })).toBeInTheDocument();
    expect(within(leadItem).getByRole("button", { name: "复制 线索" })).toBeInTheDocument();
    expect(within(runItem).getByRole("button", { name: "复制 运行 ID" })).toBeInTheDocument();
    // 复制按钮在其值所在的同一行容器内，且不再集中堆在卡片角落。
    expect(workflowItem.querySelector(".activity-run-meta-value button.copy-button")).not.toBeNull();
    expect(card.querySelector(".activity-run-copies")).toBeNull();
  });

  it("从 URL 读取筛选并转成 API 查询（日期转 UTC，不含 tenant_id）", async () => {
    mocks.search =
      "state=running&source=event&error_code=provider_timeout&started_after=2026-12-01T10:00";
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(makePage()),
    });

    render(<ActivityFeed client={client} />);

    await waitFor(() => expect(client.listActivityRuns).toHaveBeenCalled());
    expect(client.listActivityRuns).toHaveBeenCalledWith({
      state: "running",
      source: "event",
      error_code: "provider_timeout",
      started_after: new Date("2026-12-01T10:00").toISOString(),
      limit: 25,
    });
  });

  it("提交筛选写入 URL 且不携带游标", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(makePage()),
    });

    render(<ActivityFeed client={client} />);

    await chooseOption(user, screen.getByRole("combobox", { name: "运行状态" }), "retryable_failed");
    await user.type(screen.getByLabelText("错误码"), "provider_timeout");
    await user.click(screen.getByRole("button", { name: "应用筛选" }));

    expect(mocks.push).toHaveBeenCalledWith(
      "/activity?state=retryable_failed&error_code=provider_timeout",
    );
  });

  it("开始时间收成一个区间对，查询参数名与提交行为不变（CF-211）", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(makePage()),
    });

    render(<ActivityFeed client={client} />);

    const range = await screen.findByRole("group", { name: "开始时间" });
    const after = within(range).getByLabelText("不早于");
    const before = within(range).getByLabelText("不晚于");
    expect(after).toHaveAttribute("name", "started_after");
    expect(before).toHaveAttribute("name", "started_before");
    // 两个输入在同一分组容器内并排，不再是 4+1 换行。
    expect(after.closest(".filter-daterange-inputs")).toBe(before.closest(".filter-daterange-inputs"));

    await user.type(after, "2026-12-01T10:00");
    await user.type(before, "2026-12-02T10:00");
    await user.click(screen.getByRole("button", { name: "应用筛选" }));

    const href = mocks.push.mock.calls[0]?.[0] as string;
    expect(href).toContain("started_after=2026-12-01T10%3A00");
    expect(href).toContain("started_before=2026-12-02T10%3A00");
  });

  it("加载更多原样回传 next_cursor 并追加结果", async () => {
    const user = userEvent.setup();
    const listActivityRuns = vi
      .fn()
      .mockResolvedValueOnce(makePage({ items: [makeRun()], next_cursor: "cursor-1" }))
      .mockResolvedValueOnce(
        makePage({ items: [makeRun({ id: "run-2", state: "running" })], next_cursor: null }),
      );
    const client = makeClient({ listActivityRuns });

    render(<ActivityFeed client={client} />);

    await screen.findByRole("link", { name: /run-1/ });
    await user.click(screen.getByRole("button", { name: "加载更多" }));

    expect(await screen.findByRole("link", { name: /run-2/ })).toBeInTheDocument();
    expect(listActivityRuns).toHaveBeenLastCalledWith(
      expect.objectContaining({ cursor: "cursor-1", limit: 25 }),
    );
    expect(screen.getByText("已到末页")).toBeInTheDocument();
  });

  it("筛选无结果时提供清除筛选入口", async () => {
    const user = userEvent.setup();
    mocks.search = "state=cancelled";
    const client = makeClient({
      listActivityRuns: vi.fn().mockResolvedValue(makePage()),
    });

    render(<ActivityFeed client={client} />);

    expect(await screen.findByText("没有符合条件的运行记录")).toBeInTheDocument();
    // 筛选栏与空状态各有一个「清除筛选」，点击空状态里的那个。
    const clearButtons = screen.getAllByRole("button", { name: "清除筛选" });
    await user.click(clearButtons[clearButtons.length - 1]!);
    expect(mocks.push).toHaveBeenCalledWith("/activity");
  });

  it("403 显示没有访问权限，401 跳转登录", async () => {
    const forbiddenClient = makeClient({
      listActivityRuns: vi
        .fn()
        .mockRejectedValue(new ApiError(403, null, "GET /api/v1/activity/runs")),
    });
    const { unmount } = render(<ActivityFeed client={forbiddenClient} />);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(mocks.replace).not.toHaveBeenCalled();
    unmount();

    const unauthorizedClient = makeClient({
      listActivityRuns: vi
        .fn()
        .mockRejectedValue(new ApiError(401, null, "GET /api/v1/activity/runs")),
    });
    render(<ActivityFeed client={unauthorizedClient} />);

    await waitFor(() => expect(mocks.replace).toHaveBeenCalledWith("/login"));
    expect(await screen.findByText("登录已过期")).toBeInTheDocument();
  });

  it("网络错误可重试", async () => {
    const user = userEvent.setup();
    const listActivityRuns = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValueOnce(makePage({ items: [makeRun()] }));
    const client = makeClient({ listActivityRuns });

    render(<ActivityFeed client={client} />);

    expect(await screen.findByText("无法连接服务")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "重试" }));

    expect(await screen.findByRole("link", { name: /run-1/ })).toBeInTheDocument();
    expect(listActivityRuns).toHaveBeenCalledTimes(2);
  });
});
