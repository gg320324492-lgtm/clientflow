import {
  ApiError,
  NetworkError,
  type ApiClient,
  type OverviewSummary,
} from "@clientflow/api-client";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { OverviewDashboard } from "../overview-dashboard";

function zeroCounts() {
  return [
    { state: "not_started" as const, count: 0 },
    { state: "processing" as const, count: 0 },
    { state: "qualified" as const, count: 0 },
    { state: "needs_review" as const, count: 0 },
    { state: "unqualified" as const, count: 0 },
    { state: "error" as const, count: 0 },
  ];
}

function makeSummary(overrides: Partial<OverviewSummary> = {}): OverviewSummary {
  return {
    total_leads: 3,
    qualification_counts: [
      { state: "not_started" as const, count: 0 },
      { state: "processing" as const, count: 0 },
      { state: "qualified" as const, count: 1 },
      { state: "needs_review" as const, count: 2 },
      { state: "unqualified" as const, count: 0 },
      { state: "error" as const, count: 0 },
    ],
    pending_review_count: 1,
    runs_awaiting_review: 4,
    run_failures_last_24h: 2,
    generated_at: "2026-12-07T12:00:00.123456+00:00",
    window_hours: 24,
    ...overrides,
  };
}

function makeClient(
  getOverviewSummary: ApiClient["getOverviewSummary"],
): ApiClient {
  return { getOverviewSummary } as unknown as ApiClient;
}

function metricCard(name: string): HTMLElement {
  const heading = screen.getByRole("heading", { name });
  const card = heading.closest("article");
  if (!card) {
    throw new Error(`找不到指标卡片：${name}`);
  }
  return card as HTMLElement;
}

describe("总览指标渲染", () => {
  it("展示总数、待复核、失败数与六个资格状态（含 0）", async () => {
    const { container } = render(
      <OverviewDashboard client={makeClient(vi.fn().mockResolvedValue(makeSummary()))} />,
    );

    expect(await screen.findByRole("heading", { name: "运营指标" })).toBeInTheDocument();

    expect(within(metricCard("线索总数")).getByText("3")).toBeInTheDocument();
    expect(within(metricCard("待复核")).getByText("1")).toBeInTheDocument();
    expect(within(metricCard("等待复核的运行")).getByText("4")).toBeInTheDocument();
    expect(
      within(metricCard("最近 24 小时内永久失败")).getByText("2"),
    ).toBeInTheDocument();
    // CF-139: the two review numbers are separate metrics with separate
    // destinations; the lead one must keep pointing at the review queue.
    expect(within(metricCard("待复核")).getByRole("link")).toHaveAttribute(
      "href",
      "/reviews",
    );
    expect(within(metricCard("等待复核的运行")).getByRole("link")).toHaveAttribute(
      "href",
      "/activity?state=waiting_for_review",
    );
    // CF-207：四张 KPI 卡片都有底部链接，线索总数指向线索收件箱。
    expect(within(metricCard("线索总数")).getByRole("link")).toHaveAttribute("href", "/leads");
    expect(within(metricCard("最近 24 小时内永久失败")).getByRole("link")).toHaveAttribute(
      "href",
      "/activity",
    );

    const attention = screen.getByRole("heading", { name: "需要关注" });
    expect(attention).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /有线索等待人工复核/ })).toHaveAttribute(
      "href",
      "/reviews",
    );
    expect(screen.getByRole("link", { name: /最近窗口内有运行永久失败/ })).toHaveAttribute(
      "href",
      "/activity?state=permanently_failed",
    );

    const counts = within(
      screen.getByRole("list", { name: "资格状态计数" }),
    ).getAllByRole("listitem");
    expect(counts).toHaveLength(6);
    expect(counts.map((item) => item.textContent)).toEqual([
      "未开始0",
      "处理中0",
      "已确认1",
      "需要复核2",
      "已排除0",
      "处理出错0",
    ]);

    // 数量与状态标签分开呈现，便于屏幕阅读器与视觉扫描。
    expect(container.querySelector(".overview-qualification-count")).toBeTruthy();
    // CF-209：水平堆叠条只画非零状态，零值在图例中淡化但仍展示计数。
    expect(container.querySelectorAll(".overview-qualification-segment")).toHaveLength(2);
    const zeroItems = container.querySelectorAll(
      '.overview-qualification-legend-item[data-zero="true"]',
    );
    expect(zeroItems).toHaveLength(4);
    expect(container.querySelector(".overview-qualification-bar")).toBeTruthy();
  });

  it("全零数据仍然展示所有状态，并给出空数据提示", async () => {
    render(
      <OverviewDashboard
        client={makeClient(
          vi.fn().mockResolvedValue(
            makeSummary({
              total_leads: 0,
              qualification_counts: zeroCounts(),
              pending_review_count: 0,
              runs_awaiting_review: 0,
              run_failures_last_24h: 0,
            }),
          ),
        )}
      />,
    );

    expect(await screen.findByText("还没有线索")).toBeInTheDocument();
    expect(screen.getAllByText("0").length).toBeGreaterThan(0);
    expect(
      within(screen.getByRole("list", { name: "资格状态计数" })).getAllByRole(
        "listitem",
      ),
    ).toHaveLength(6);
    expect(screen.getByRole("link", { name: "打开线索收件箱" })).toHaveAttribute(
      "href",
      "/leads",
    );
  });

  it("展示 generated_at 与 window_hours，并提供到复核队列和活动记录的链接", async () => {
    const { container } = render(
      <OverviewDashboard client={makeClient(vi.fn().mockResolvedValue(makeSummary()))} />,
    );

    await screen.findByRole("heading", { name: "运营指标" });

    const time = container.querySelector("time");
    expect(time).toHaveAttribute("datetime", "2026-12-07T12:00:00.123456+00:00");
    expect(time?.textContent).toMatch(/2026/);
    expect(screen.getByText("最近 24 小时")).toBeInTheDocument();

    expect(screen.getByRole("link", { name: "前往复核队列" })).toHaveAttribute(
      "href",
      "/reviews",
    );
    expect(screen.getByRole("link", { name: "查看活动记录" })).toHaveAttribute(
      "href",
      "/activity",
    );
  });
});

describe("总览错误态", () => {
  it("401 提示重新登录", async () => {
    render(
      <OverviewDashboard
        client={makeClient(
          vi.fn().mockRejectedValue(
            new ApiError(401, { status: 401, code: "unauthorized" }, "GET /api/v1/overview/summary"),
          ),
        )}
      />,
    );

    expect(await screen.findByText("登录已过期")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "重新登录" })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  it("403 提示联系管理员，而不是跳转登录页", async () => {
    render(
      <OverviewDashboard
        client={makeClient(
          vi.fn().mockRejectedValue(
            new ApiError(
              403,
              { status: 403, code: "permission_denied", detail: "缺少 dashboard:read 权限。" },
              "GET /api/v1/overview/summary",
            ),
          ),
        )}
      />,
    );

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(
      screen.getByText("请联系工作区管理员调整权限后重试。"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "重新登录" })).not.toBeInTheDocument();
  });

  it("网络错误可重试，并在成功后展示指标", async () => {
    const getOverviewSummary = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValue(makeSummary());
    render(<OverviewDashboard client={makeClient(getOverviewSummary)} />);

    expect(await screen.findByText("无法连接服务")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "重试" }));

    expect(await screen.findByRole("heading", { name: "运营指标" })).toBeInTheDocument();
    expect(getOverviewSummary).toHaveBeenCalledTimes(2);
  });
});

describe("需要关注空态（CF-211）", () => {
  it("无需处理时展示柔和的对勾正常态（role=status + 本地化文案），不再用虚线空态", async () => {
    render(
      <OverviewDashboard
        client={makeClient(
          vi.fn().mockResolvedValue(
            makeSummary({ pending_review_count: 0, run_failures_last_24h: 0 }),
          ),
        )}
      />,
    );

    expect(await screen.findByRole("heading", { name: "运营指标" })).toBeInTheDocument();
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("一切正常，当前没有需要处理的事项。");
    expect(status).toHaveClass("overview-attention-empty");
    expect(status.querySelector(".overview-attention-ok-icon svg")).not.toBeNull();
    expect(screen.queryByRole("link", { name: /有线索等待人工复核/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /最近窗口内有运行永久失败/ })).not.toBeInTheDocument();
    // 区块标题仍在，只是内容转为积极的正常态。
    expect(screen.getByRole("heading", { name: "需要关注" })).toBeInTheDocument();
  });
});
