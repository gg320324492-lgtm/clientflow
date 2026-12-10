import {
  createApiClient,
  type ApiClient,
  type RunActivityDetail,
  type StepActivity,
  type StepReviewDecisionRequest,
} from "@clientflow/api-client";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  permissions: ["workflow:read", "review:resolve"] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/activity/runs/run-1",
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { RunDetailView } from "../run-detail-view";
import { STEP_REVIEW_REASON_MAX_LENGTH } from "../step-review-panel";

const RUN_ID = "run-1";
const REVIEW_PATH = "/api/v1/runs/run-1/review";
const DETAIL_PATH = "/api/v1/activity/runs/run-1";

function makeStep(
  overrides: Partial<StepActivity> & Pick<StepActivity, "id" | "node_id">,
): StepActivity {
  return {
    node_type: "human_review",
    state: "needs_review",
    attempt_count: 1,
    input_summary: null,
    output_summary: null,
    safe_error: null,
    started_at: "2026-12-10T02:00:00Z",
    finished_at: null,
    created_at: "2026-12-09T23:59:00Z",
    updated_at: "2026-12-10T02:00:00Z",
    attempts: [],
    ...overrides,
  };
}

function makeDetail(
  steps: StepActivity[],
  state: RunActivityDetail["state"] = "waiting_for_review",
): RunActivityDetail {
  return {
    id: RUN_ID,
    workflow_id: "workflow-1",
    workflow_version_id: "version-1",
    lead_id: "lead-1",
    state,
    trigger: "event",
    correlation_id: "correlation-1",
    request_id: "request-1",
    started_at: "2026-12-10T01:59:00Z",
    finished_at: null,
    created_at: "2026-12-10T01:58:00Z",
    updated_at: "2026-12-10T02:00:00Z",
    input_summary: { lead_id: "lead-1" },
    steps,
    operations: [],
    timeline: [],
  };
}

function jsonResponse(status: number, body: unknown, contentType = "application/json"): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": contentType },
  });
}

interface ReviewCall {
  url: string;
  method: string;
  body: StepReviewDecisionRequest;
}

interface Backend {
  client: ApiClient;
  reviewCalls: ReviewCall[];
  detailCalls: () => number;
}

/**
 * 用真实 API 客户端 + 假 fetch 驱动运行详情页。
 *
 * 详情按 `details` 顺序返回（取完最后一个后重复），`onDetail` 可让某一次请求
 * 改返别的响应；复核请求交给 `onReview`，默认返回 200。测试因此同时校验
 * 「打到哪个路径、带什么 body」。
 */
function makeBackend(options: {
  details: RunActivityDetail[];
  onReview?: (body: StepReviewDecisionRequest) => Response;
  onDetail?: (index: number) => Response | null;
}): Backend {
  const reviewCalls: ReviewCall[] = [];
  let detailCount = 0;

  const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url === REVIEW_PATH) {
      const body = JSON.parse(String(init?.body)) as StepReviewDecisionRequest;
      reviewCalls.push({ url, method: init?.method ?? "GET", body });
      return (
        options.onReview?.(body) ??
        jsonResponse(200, {
          run_id: RUN_ID,
          step_run_id: body.step_run_id,
          step_state: body.decision === "continue" ? "succeeded" : "permanently_failed",
          run_state: "running",
          decided_at: "2026-12-10T02:05:00Z",
        })
      );
    }
    if (url === DETAIL_PATH) {
      const index = detailCount;
      detailCount += 1;
      const override = options.onDetail?.(index) ?? null;
      if (override) {
        return override;
      }
      return jsonResponse(200, options.details[Math.min(index, options.details.length - 1)]);
    }
    // 重试预览等面板的请求：本次不关心，按 403 处理。
    return jsonResponse(403, { status: 403, code: "permission_denied", detail: "not allowed" });
  }) as unknown as typeof fetch;

  return {
    client: createApiClient({ fetchImpl }),
    reviewCalls,
    detailCalls: () => detailCount,
  };
}

const normalizeStep = makeStep({
  id: "step-normalize",
  node_id: "normalize",
  node_type: "transform",
  state: "succeeded",
  finished_at: "2026-12-10T01:59:30Z",
});
const reviewStep = makeStep({ id: "step-review", node_id: "check_quality" });
const notifyStep = makeStep({
  id: "step-notify",
  node_id: "notify_owner",
  node_type: "action",
  state: "pending",
  started_at: null,
});

const waitingDetail = makeDetail([normalizeStep, reviewStep, notifyStep]);

function reviewPanel(): HTMLElement {
  return screen.getByRole("region", { name: "人工复核" });
}

function stepsRegion(): HTMLElement {
  return screen.getByRole("region", { name: "步骤与尝试" });
}

function overviewRegion(): HTMLElement {
  return screen.getByRole("region", { name: "运行概览" });
}

/** 步骤列表中某个节点所在的那一行。 */
function stepRow(nodeId: string): HTMLElement {
  const row = within(stepsRegion())
    .getAllByRole("listitem")
    .find((item) => within(item).queryByText(nodeId) !== null);
  if (!row) {
    throw new Error(`步骤列表里没有 ${nodeId}`);
  }
  return row;
}

async function renderView(client: ApiClient): Promise<void> {
  render(<RunDetailView runId={RUN_ID} client={client} />);
  await screen.findByRole("heading", { name: "运行概览" });
}

beforeEach(() => {
  mocks.replace.mockReset();
  mocks.permissions = ["workflow:read", "review:resolve"];
});

describe("运行详情的人工复核面板", () => {
  it("没有待复核步骤时不渲染面板", async () => {
    const backend = makeBackend({
      details: [makeDetail([normalizeStep], "running")],
    });

    await renderView(backend.client);

    expect(screen.queryByRole("region", { name: "人工复核" })).not.toBeInTheDocument();
    expect(within(overviewRegion()).getByText("运行中")).toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(0);
  });

  it("run 停在 waiting_for_review 时列出 needs_review 步骤的节点与状态", async () => {
    const backend = makeBackend({ details: [waitingDetail] });

    await renderView(backend.client);

    const panel = reviewPanel();
    expect(within(panel).getByText("check_quality")).toBeInTheDocument();
    expect(within(panel).getByText("待人工复核")).toBeInTheDocument();
    expect(within(panel).getByText("needs_review")).toBeInTheDocument();
    expect(within(panel).getByText("step-review")).toBeInTheDocument();
    expect(within(overviewRegion()).getByText("等待复核")).toBeInTheDocument();
    // 不在待复核状态的步骤不出现在面板里。
    expect(within(panel).queryByText("normalize")).not.toBeInTheDocument();
    expect(within(panel).queryByText("notify_owner")).not.toBeInTheDocument();
  });

  it("填理由点「继续」：请求打到 /api/v1/runs/{run_id}/review，刷新后显示步骤成功、运行继续", async () => {
    const user = userEvent.setup();
    const afterContinue = makeDetail(
      [
        normalizeStep,
        makeStep({
          id: "step-review",
          node_id: "check_quality",
          state: "succeeded",
          finished_at: "2026-12-10T02:05:00Z",
        }),
        makeStep({
          id: "step-notify",
          node_id: "notify_owner",
          node_type: "action",
          state: "running",
          started_at: "2026-12-10T02:05:01Z",
        }),
      ],
      "running",
    );
    const backend = makeBackend({ details: [waitingDetail, afterContinue] });

    await renderView(backend.client);
    await user.type(within(reviewPanel()).getByLabelText(/复核理由/), "人工确认结果可用");
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    await waitFor(() => expect(backend.reviewCalls).toHaveLength(1));
    expect(backend.reviewCalls[0]).toEqual({
      url: REVIEW_PATH,
      method: "POST",
      body: {
        step_run_id: "step-review",
        decision: "continue",
        reason: "人工确认结果可用",
      },
    });

    // 详情被重新拉取，面板如实反映服务端返回的新状态。
    await waitFor(() => expect(backend.detailCalls()).toBe(2));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "人工复核" })).not.toBeInTheDocument(),
    );
    expect(within(stepRow("check_quality")).getByText("已成功")).toBeInTheDocument();
    expect(within(stepRow("notify_owner")).getByText("运行中")).toBeInTheDocument();
    expect(within(overviewRegion()).getByText("运行中")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("已记录复核结论");
    expect(screen.getByRole("status")).toHaveTextContent("check_quality");
    expect(backend.reviewCalls).toHaveLength(1);
  });

  it("点「终止该分支」：decision 为 terminate，刷新后显示步骤永久失败、后继跳过", async () => {
    const user = userEvent.setup();
    const afterTerminate = makeDetail(
      [
        normalizeStep,
        makeStep({
          id: "step-review",
          node_id: "check_quality",
          state: "permanently_failed",
          finished_at: "2026-12-10T02:05:00Z",
        }),
        makeStep({
          id: "step-notify",
          node_id: "notify_owner",
          node_type: "action",
          state: "skipped",
          started_at: null,
        }),
      ],
      "permanently_failed",
    );
    const backend = makeBackend({ details: [waitingDetail, afterTerminate] });

    await renderView(backend.client);
    await user.type(within(reviewPanel()).getByLabelText(/复核理由/), "结果不可接受，终止分支");
    await user.click(within(reviewPanel()).getByRole("button", { name: "终止该分支" }));

    await waitFor(() => expect(backend.reviewCalls).toHaveLength(1));
    expect(backend.reviewCalls[0]?.body).toEqual({
      step_run_id: "step-review",
      decision: "terminate",
      reason: "结果不可接受，终止分支",
    });

    await waitFor(() => expect(backend.detailCalls()).toBe(2));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "人工复核" })).not.toBeInTheDocument(),
    );
    expect(within(stepRow("check_quality")).getByText("永久失败")).toBeInTheDocument();
    expect(within(stepRow("notify_owner")).getByText("已跳过")).toBeInTheDocument();
    expect(within(overviewRegion()).getByText("永久失败")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("已记录复核结论");
  });

  it("复核成功后刷新详情失败：进入错误态，不把旧详情当成新状态", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({
      details: [waitingDetail],
      onDetail: (index) =>
        index === 1
          ? jsonResponse(
              500,
              { status: 500, code: "internal_error", detail: "刷新详情时后端出错" },
              "application/problem+json",
            )
          : null,
    });

    await renderView(backend.client);
    await user.type(within(reviewPanel()).getByLabelText(/复核理由/), "人工确认结果可用");
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    await waitFor(() => expect(backend.detailCalls()).toBe(2));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("请求失败");
    expect(alert).toHaveTextContent("刷新详情时后端出错");
    expect(screen.queryByRole("region", { name: "人工复核" })).not.toBeInTheDocument();
    expect(screen.queryByText("已记录复核结论")).not.toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(1);
  });

  it("理由为空时前端拦截，不发请求", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({ details: [waitingDetail] });

    await renderView(backend.client);
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    expect(await within(reviewPanel()).findByText("请填写复核理由。")).toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(0);
    expect(backend.detailCalls()).toBe(1);

    await user.click(within(reviewPanel()).getByRole("button", { name: "终止该分支" }));
    expect(backend.reviewCalls).toHaveLength(0);
  });

  it("理由只有空白时前端拦截，不发请求", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({ details: [waitingDetail] });

    await renderView(backend.client);
    await user.type(within(reviewPanel()).getByLabelText(/复核理由/), "   ");
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    expect(await within(reviewPanel()).findByText("请填写复核理由。")).toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(0);
  });

  it("理由超长时前端拦截，不发请求", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({ details: [waitingDetail] });

    await renderView(backend.client);
    fireEvent.change(within(reviewPanel()).getByLabelText(/复核理由/), {
      target: { value: "理".repeat(STEP_REVIEW_REASON_MAX_LENGTH + 1) },
    });
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    expect(
      await within(reviewPanel()).findByText(
        `复核理由不能超过 ${STEP_REVIEW_REASON_MAX_LENGTH} 个字符。`,
      ),
    ).toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(0);
    expect(backend.detailCalls()).toBe(1);
  });

  it("理由恰好 2000 字符时放行，提交去空白后的原文", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({
      details: [waitingDetail, makeDetail([normalizeStep], "running")],
    });
    const reason = "理".repeat(STEP_REVIEW_REASON_MAX_LENGTH);

    await renderView(backend.client);
    fireEvent.change(within(reviewPanel()).getByLabelText(/复核理由/), {
      target: { value: ` ${reason} ` },
    });
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    await waitFor(() => expect(backend.reviewCalls).toHaveLength(1));
    expect(backend.reviewCalls[0]?.body.reason).toBe(reason);
    expect(backend.reviewCalls[0]?.body.reason).toHaveLength(STEP_REVIEW_REASON_MAX_LENGTH);
  });

  it("没有 review:resolve 权限时按钮禁用并说明，且不发请求", async () => {
    const user = userEvent.setup();
    mocks.permissions = ["workflow:read", "operation:retry"];
    const backend = makeBackend({ details: [waitingDetail] });

    await renderView(backend.client);

    const panel = reviewPanel();
    expect(within(panel).getByText("当前角色只能查看，不能记录复核结论。")).toBeInTheDocument();
    const continueButton = within(panel).getByRole("button", { name: "继续" });
    const terminateButton = within(panel).getByRole("button", { name: "终止该分支" });
    expect(continueButton).toBeDisabled();
    expect(terminateButton).toBeDisabled();
    expect(continueButton).toHaveAccessibleDescription("当前角色只能查看，不能记录复核结论。");
    expect(terminateButton).toHaveAccessibleDescription("当前角色只能查看，不能记录复核结论。");

    await user.type(within(panel).getByLabelText(/复核理由/), "尝试提交");
    await user.click(continueButton);
    await user.click(terminateButton);

    expect(backend.reviewCalls).toHaveLength(0);
    expect(backend.detailCalls()).toBe(1);
  });

  it("409 重复决策：显示「该步骤已被处理」与原始 code/detail，不伪装成功", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({
      details: [
        waitingDetail,
        makeDetail(
          [
            normalizeStep,
            makeStep({
              id: "step-review",
              node_id: "check_quality",
              state: "succeeded",
              finished_at: "2026-12-10T02:04:00Z",
            }),
            notifyStep,
          ],
          "running",
        ),
      ],
      onReview: () =>
        jsonResponse(
          409,
          {
            status: 409,
            code: "invalid_step_transition",
            detail: "Step cannot move from succeeded to succeeded.",
            request_id: "request-1",
          },
          "application/problem+json",
        ),
    });

    await renderView(backend.client);
    await user.type(within(reviewPanel()).getByLabelText(/复核理由/), "重复提交");
    await user.click(within(reviewPanel()).getByRole("button", { name: "继续" }));

    const panel = reviewPanel();
    const alert = await within(panel).findByRole("alert");
    expect(alert).toHaveTextContent("该步骤已被处理");
    expect(alert).toHaveTextContent("Step cannot move from succeeded to succeeded.");
    expect(alert).toHaveTextContent("invalid_step_transition");
    expect(screen.queryByText("已记录复核结论")).not.toBeInTheDocument();
    expect(within(panel).getByText("check_quality")).toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(1);
    // 冲突后不自动重拉，详情仍是决策前的状态。
    expect(backend.detailCalls()).toBe(1);

    // 用户点「刷新详情」后才拿到别人已经处理过的状态。
    await user.click(within(panel).getByRole("button", { name: "刷新详情" }));
    await waitFor(() => expect(backend.detailCalls()).toBe(2));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "人工复核" })).not.toBeInTheDocument(),
    );
    expect(within(stepRow("check_quality")).getByText("已成功")).toBeInTheDocument();
    expect(backend.reviewCalls).toHaveLength(1);
  });

  it("其他 4xx：原样展示 problem-details 的 code 与 detail", async () => {
    const user = userEvent.setup();
    const backend = makeBackend({
      details: [waitingDetail],
      onReview: () =>
        jsonResponse(
          403,
          {
            status: 403,
            code: "permission_denied",
            detail: "review:resolve permission is required.",
          },
          "application/problem+json",
        ),
    });

    await renderView(backend.client);
    await user.type(within(reviewPanel()).getByLabelText(/复核理由/), "权限已被收回");
    await user.click(within(reviewPanel()).getByRole("button", { name: "终止该分支" }));

    const alert = await within(reviewPanel()).findByRole("alert");
    expect(alert).toHaveTextContent("没有访问权限");
    expect(alert).toHaveTextContent("review:resolve permission is required.");
    expect(alert).toHaveTextContent("permission_denied");
    expect(alert).not.toHaveTextContent("该步骤已被处理");
    expect(screen.queryByText("已记录复核结论")).not.toBeInTheDocument();
  });

  it("同一运行有多个待复核步骤时逐个列出，各自独立提交，草稿不丢", async () => {
    const user = userEvent.setup();
    const secondReview = makeStep({ id: "step-review-2", node_id: "approve_discount" });
    const twoPending = makeDetail([normalizeStep, reviewStep, secondReview, notifyStep]);
    const afterFirst = makeDetail([
      normalizeStep,
      makeStep({
        id: "step-review",
        node_id: "check_quality",
        state: "succeeded",
        finished_at: "2026-12-10T02:05:00Z",
      }),
      secondReview,
      notifyStep,
    ]);
    const backend = makeBackend({ details: [twoPending, afterFirst] });

    await renderView(backend.client);

    const panel = reviewPanel();
    expect(within(panel).getAllByRole("listitem")).toHaveLength(2);
    expect(within(panel).getByText("check_quality")).toBeInTheDocument();
    expect(within(panel).getByText("approve_discount")).toBeInTheDocument();
    const reasonFields = within(panel).getAllByLabelText(/复核理由/);
    expect(reasonFields).toHaveLength(2);

    // 先在第二个步骤的表单里写草稿，再提交第一个步骤。
    await user.type(reasonFields[1]!, "折扣需要再确认");
    await user.type(reasonFields[0]!, "质量检查通过");
    await user.click(within(panel).getAllByRole("button", { name: "继续" })[0]!);

    await waitFor(() => expect(backend.reviewCalls).toHaveLength(1));
    expect(backend.reviewCalls[0]?.body).toEqual({
      step_run_id: "step-review",
      decision: "continue",
      reason: "质量检查通过",
    });

    // 刷新后只剩第二个步骤，它的草稿还在。
    await waitFor(() => expect(backend.detailCalls()).toBe(2));
    await waitFor(() => expect(within(reviewPanel()).getAllByRole("listitem")).toHaveLength(1));
    const remaining = reviewPanel();
    expect(within(remaining).getByText("approve_discount")).toBeInTheDocument();
    expect(within(remaining).queryByText("check_quality")).not.toBeInTheDocument();
    expect(within(remaining).getByLabelText(/复核理由/)).toHaveValue("折扣需要再确认");
    expect(within(stepRow("check_quality")).getByText("已成功")).toBeInTheDocument();

    await user.click(within(remaining).getByRole("button", { name: "终止该分支" }));
    await waitFor(() => expect(backend.reviewCalls).toHaveLength(2));
    expect(backend.reviewCalls[1]?.body).toEqual({
      step_run_id: "step-review-2",
      decision: "terminate",
      reason: "折扣需要再确认",
    });
  });
});
