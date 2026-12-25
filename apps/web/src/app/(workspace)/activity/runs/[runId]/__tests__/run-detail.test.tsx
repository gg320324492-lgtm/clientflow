import {
  ApiError,
  type ApiClient,
  type RetryPreviewResponse,
  type RunActivityDetail,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

function makeDetail(overrides: Partial<RunActivityDetail> = {}): RunActivityDetail {
  return {
    id: "run-1",
    workflow_id: "workflow-1",
    workflow_version_id: "version-1",
    lead_id: "lead-1",
    state: "permanently_failed",
    trigger: "event",
    correlation_id: "correlation-1",
    request_id: "request-1",
    started_at: "2026-12-07T02:00:00Z",
    finished_at: "2026-12-07T02:00:30Z",
    created_at: "2026-12-07T01:59:00Z",
    updated_at: "2026-12-07T02:00:31Z",
    input_summary: { lead_id: "lead-1", attempt: 2 },
    steps: [
      {
        id: "step-1",
        node_id: "write_crm",
        node_type: "action",
        state: "permanently_failed",
        attempt_count: 2,
        input_summary: null,
        output_summary: null,
        safe_error: {
          code: "provider_rejected",
          category: "permanent",
          message: "提供方拒绝写入",
        },
        started_at: "2026-12-07T02:00:00Z",
        finished_at: "2026-12-07T02:00:30Z",
        created_at: "2026-12-07T01:59:30Z",
        updated_at: "2026-12-07T02:00:30Z",
        attempts: [
          {
            id: "attempt-1",
            attempt_number: 1,
            state: "failed",
            started_at: "2026-12-07T02:00:00Z",
            finished_at: "2026-12-07T02:00:10Z",
            safe_error: null,
          },
          {
            id: "attempt-2",
            attempt_number: 2,
            state: "failed",
            started_at: "2026-12-07T02:00:20Z",
            finished_at: "2026-12-07T02:00:30Z",
            safe_error: null,
          },
        ],
      },
    ],
    operations: [
      {
        id: "operation-1",
        run_id: "run-1",
        step_run_id: "step-1",
        provider: "crm",
        operation_type: "contact.upsert",
        state: "outcome_unknown",
        attempt_count: 1,
        external_id: null,
        created_at: "2026-12-07T02:00:00Z",
        submitted_at: "2026-12-07T02:00:05Z",
        last_attempt_at: "2026-12-07T02:00:05Z",
        completed_at: null,
        last_error: {
          code: "outcome_unknown",
          category: "unknown",
          message: "无法确认提供方是否已执行",
        },
      },
    ],
    timeline: [
      {
        event_id: "event-1",
        event_type: "run.created",
        occurred_at: "2026-12-07T01:59:00Z",
        actor: { type: "event", id: "source-1", label: "线索创建事件" },
        run_id: "run-1",
        step_run_id: null,
        step_attempt_id: null,
        operation_id: null,
        operation_attempt_id: null,
        state: "queued",
        summary: "运行已创建",
        safe_error: null,
      },
      {
        event_id: "event-2",
        event_type: "operation.state_changed",
        occurred_at: "2026-12-07T02:00:05Z",
        actor: { type: "provider", id: null, label: "CRM" },
        run_id: "run-1",
        step_run_id: "step-1",
        step_attempt_id: "attempt-1",
        operation_id: "operation-1",
        operation_attempt_id: null,
        state: "outcome_unknown",
        summary: "外部写入结果未知",
        safe_error: null,
      },
    ],
    ...overrides,
  };
}

function makePreview(overrides: Partial<RetryPreviewResponse> = {}): RetryPreviewResponse {
  return {
    run_id: "run-1",
    run_state: "retryable_failed",
    policy: {
      max_attempts: 5,
      base_delay_seconds: 30,
      multiplier: 2,
      max_delay_seconds: 600,
      jitter_ratio: 0.2,
    },
    items: [
      {
        step_run_id: "step-safe",
        node_id: "send_email",
        node_type: "action",
        step_state: "retryable_failed",
        attempt_count: 1,
        next_attempt_number: 2,
        failure_class: "transient",
        reason: "eligible",
        retryable: true,
        requires_review_ack: false,
        delay_seconds: 0,
        not_before: null,
        external_operation_id: null,
        external_operation_state: null,
        detail: "提供商暂时不可用",
      },
      {
        step_run_id: "step-blocked",
        node_id: "write_crm",
        node_type: "action",
        step_state: "needs_review",
        attempt_count: 2,
        next_attempt_number: 3,
        failure_class: "unknown",
        reason: "outcome_unknown",
        retryable: false,
        requires_review_ack: true,
        delay_seconds: 120,
        not_before: "2026-12-07T02:05:00Z",
        external_operation_id: "operation-1",
        external_operation_state: "outcome_unknown",
        detail: "需要先对账",
      },
    ],
    generated_at: "2026-12-07T02:01:00Z",
    ...overrides,
  };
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
  mocks.replace.mockReset();
  mocks.permissions = ["workflow:read", "operation:retry"];
});

describe("运行详情", () => {
  it("展示运行本体、步骤尝试、外部操作与有序时间线", async () => {
    const client = makeClient({
      getRunActivity: vi.fn().mockResolvedValue(makeDetail()),
    });

    render(<RunDetailView runId="run-1" client={client} />);

    expect(await screen.findByRole("heading", { name: "运行概览" })).toBeInTheDocument();
    expect(screen.getAllByText("永久失败").length).toBeGreaterThan(0);
    expect(screen.getByText("workflow-1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "lead-1" })).toHaveAttribute(
      "href",
      "/leads/lead-1",
    );

    // CF-211：长 ID 字段跨 2 列（run-definition-wide），避免 UUID 在窄列里断成两行。
    const overview = screen.getByRole("heading", { name: "运行概览" }).closest("section") as HTMLElement;
    const wideFields = overview.querySelectorAll(".run-definition-wide");
    expect(wideFields).toHaveLength(5);
    for (const value of ["workflow-1", "version-1", "correlation-1", "request-1"]) {
      expect(within(overview).getByText(value).closest(".run-definition-wide")).not.toBeNull();
    }
    expect(
      within(overview).getByRole("link", { name: "lead-1" }).closest(".run-definition-wide"),
    ).not.toBeNull();

    expect(screen.getByText("write_crm")).toBeInTheDocument();
    expect(screen.getByText("尝试 2 次")).toBeInTheDocument();
    expect(screen.getByText("第 2 次尝试")).toBeInTheDocument();
    expect(screen.getByText("[永久性] provider_rejected：提供方拒绝写入")).toBeInTheDocument();

    expect(screen.getByText("外部操作")).toBeInTheDocument();
    expect(screen.getAllByText("结果未知").length).toBeGreaterThan(0);
    expect(screen.getByText(/外部副作用结果未知/)).toBeInTheDocument();
    expect(screen.getByText("[未知] outcome_unknown：无法确认提供方是否已执行")).toBeInTheDocument();

    const timeline = screen.getByRole("heading", { name: "时间线" });
    expect(timeline).toBeInTheDocument();
    expect(screen.getByText("运行已创建")).toBeInTheDocument();
    expect(screen.getByText("外部写入结果未知")).toBeInTheDocument();
  });

  it("时间线渲染人工复核决策：决策者、决策与理由（CF-140）", async () => {
    const detail = makeDetail();
    detail.timeline.push({
      event_id: "review-1",
      event_type: "review.decided",
      occurred_at: "2026-12-07T02:00:20Z",
      actor: { type: "user", id: "membership-1", label: "Ada Reviewer" },
      run_id: "run-1",
      step_run_id: "step-1",
      step_attempt_id: null,
      operation_id: null,
      operation_attempt_id: null,
      state: "continue",
      summary:
        "A reviewer continued step write_crm (action). Reason: 已核对原咨询内容，继续执行",
      safe_error: null,
    });
    const client = makeClient({
      getRunActivity: vi.fn().mockResolvedValue(detail),
    });

    render(<RunDetailView runId="run-1" client={client} />);

    expect(await screen.findByText("复核决策：继续")).toBeInTheDocument();
    expect(screen.getByText("Ada Reviewer（user）")).toBeInTheDocument();
    expect(screen.getByText(/已核对原咨询内容，继续执行/)).toBeInTheDocument();
  });

  it("重试预览如实展示安全与不安全步骤，且不提供可点击的执行入口", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      getRunActivity: vi.fn().mockResolvedValue(makeDetail()),
      previewRetry: vi.fn().mockResolvedValue(makePreview()),
    });

    render(<RunDetailView runId="run-1" client={client} />);

    await screen.findByRole("heading", { name: "运行概览" });
    await user.click(screen.getByRole("button", { name: "检查重试资格" }));

    expect(await screen.findByText("send_email")).toBeInTheDocument();
    expect(client.previewRetry).toHaveBeenCalledWith("run-1");

    // 安全步骤：只说明可重试，按钮仍禁用。
    expect(
      screen.getByText("预览显示该步骤可安全重试；本页只读，不执行重试。"),
    ).toBeInTheDocument();

    // 不安全步骤：原因、需复核确认与外部副作用状态都显式呈现。
    expect(screen.getByText(/不可重试：外部副作用结果未知，需先对账/)).toBeInTheDocument();
    expect(screen.getByText(/需要人工复核确认后才可重试/)).toBeInTheDocument();
    expect(screen.getByText(/外部操作状态：/)).toBeInTheDocument();

    const retryButtons = screen.getAllByRole("button", { name: "重试（本页只读）" });
    expect(retryButtons).toHaveLength(2);
    for (const button of retryButtons) {
      expect(button).toBeDisabled();
    }
  });

  it("没有 operation:retry 权限时不发预览请求", async () => {
    mocks.permissions = ["workflow:read"];
    const client = makeClient({
      getRunActivity: vi.fn().mockResolvedValue(makeDetail()),
    });

    render(<RunDetailView runId="run-1" client={client} />);

    await screen.findByRole("heading", { name: "运行概览" });
    expect(screen.queryByRole("button", { name: "检查重试资格" })).not.toBeInTheDocument();
    expect(screen.getByText(/无法查看重试资格预览/)).toBeInTheDocument();
    expect(client.previewRetry).not.toHaveBeenCalled();
  });

  it("404 显示「运行不存在或无权访问」并可返回列表", async () => {
    const client = makeClient({
      getRunActivity: vi
        .fn()
        .mockRejectedValue(new ApiError(404, null, "GET /api/v1/activity/runs/missing")),
    });

    render(<RunDetailView runId="missing" client={client} />);

    expect(await screen.findByText("运行不存在或无权访问")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "返回活动记录" })).toHaveAttribute(
      "href",
      "/activity",
    );
  });

  it("403 显示没有访问权限，401 跳转登录", async () => {
    const forbidden = makeClient({
      getRunActivity: vi.fn().mockRejectedValue(new ApiError(403, null, "GET")),
    });
    const { unmount } = render(<RunDetailView runId="run-1" client={forbidden} />);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(mocks.replace).not.toHaveBeenCalled();
    unmount();

    const unauthorized = makeClient({
      getRunActivity: vi.fn().mockRejectedValue(new ApiError(401, null, "GET")),
    });
    render(<RunDetailView runId="run-1" client={unauthorized} />);

    await waitFor(() => expect(mocks.replace).toHaveBeenCalledWith("/login"));
    expect(await screen.findByText("登录已过期")).toBeInTheDocument();
  });
});
