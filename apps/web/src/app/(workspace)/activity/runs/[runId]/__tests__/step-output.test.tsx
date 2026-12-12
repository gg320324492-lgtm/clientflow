import { type ApiClient, type RunActivityDetail } from "@clientflow/api-client";
import { render, screen } from "@testing-library/react";
import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  permissions: ["workflow:read", "operation:retry"] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/activity/runs/run-1",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { RunDetailView } from "../run-detail-view";

function makeDetail(steps: RunActivityDetail["steps"]): RunActivityDetail {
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
    updated_at: "2026-12-07T02:00:31Z",
    input_summary: { lead_id: "lead-1" },
    steps,
    operations: [],
    timeline: [],
  };
}

function makeStep(overrides: Partial<RunActivityDetail["steps"][number]> = {}) {
  return {
    id: "step-1",
    node_id: "write_crm",
    node_type: "action",
    state: "succeeded",
    attempt_count: 1,
    input_summary: null,
    output_summary: null,
    safe_error: null,
    started_at: "2026-12-07T02:00:00Z",
    finished_at: "2026-12-07T02:00:30Z",
    created_at: "2026-12-07T01:59:30Z",
    updated_at: "2026-12-07T02:00:31Z",
    attempts: [],
    ...overrides,
  };
}

function makeClient(detail: RunActivityDetail): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    listActivityRuns: vi.fn(),
    getRunActivity: vi.fn().mockResolvedValue(detail),
    previewRetry: vi.fn(),
    logout: vi.fn(),
  } as unknown as ApiClient;
}

beforeEach(() => {
  mocks.replace.mockReset();
  mocks.permissions = ["workflow:read", "operation:retry"];
});

describe("步骤输出（已脱敏）", () => {
  it("有 output_summary 时渲染折叠块，展开后显示标量键值与嵌套 JSON", async () => {
    const detail = makeDetail([
      makeStep({
        output_summary: {
          qualified: true,
          score: 87,
          routing: { node: "send_email", reason: "high_score" },
          tags: ["vip", "enterprise"],
        },
      }),
    ]);

    render(<RunDetailView runId="run-1" client={makeClient(detail)} />);

    const summary = await screen.findByText("步骤输出（已脱敏）");
    expect(summary).toBeInTheDocument();

    // 折叠块存在但内容默认不可见（jsdom 中 collapsed content 仍在 DOM 里，用 visibility 检查）
    expect(screen.queryByText("qualified")).not.toBeVisible();

    // 展开
    summary.click();

    expect(screen.getByText("qualified")).toBeInTheDocument();
    expect(screen.getByText("是")).toBeInTheDocument();
    expect(screen.getByText("87")).toBeInTheDocument();
    expect(
      screen.getByLabelText("routing 的嵌套值"),
    ).toHaveTextContent(/"node": "send_email"/);
    expect(
      screen.getByLabelText("tags 的嵌套值"),
    ).toHaveTextContent(/"vip"/);
  });

  it("null 与空对象不渲染折叠块", async () => {
    const detail = makeDetail([
      makeStep({ output_summary: null }),
      makeStep({ id: "step-2", output_summary: {} }),
    ]);

    render(<RunDetailView runId="run-1" client={makeClient(detail)} />);

    await screen.findByRole("heading", { name: "运行概览" });
    expect(screen.queryByText("步骤输出（已脱敏）")).not.toBeInTheDocument();
  });

  it("值含空数组/空对象时仍渲染折叠块，显示空值占位", async () => {
    const detail = makeDetail([
      makeStep({
        output_summary: { empty_array: [], empty_obj: {} },
      }),
    ]);

    render(<RunDetailView runId="run-1" client={makeClient(detail)} />);

    await screen.findByText("步骤输出（已脱敏）");
    screen.getByText("步骤输出（已脱敏）").click();

    expect(screen.getByText("[]")).toBeInTheDocument();
    expect(screen.getByText("{}")).toBeInTheDocument();
  });

  it("布尔显示「是/否」，值 null 显示「—」", async () => {
    const detail = makeDetail([
      makeStep({
        output_summary: { flag: true, other_flag: false, nothing: null },
      }),
    ]);

    render(<RunDetailView runId="run-1" client={makeClient(detail)} />);

    await screen.findByText("步骤输出（已脱敏）");
    screen.getByText("步骤输出（已脱敏）").click();

    expect(screen.getByText("是")).toBeInTheDocument();
    expect(screen.getByText("否")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});
