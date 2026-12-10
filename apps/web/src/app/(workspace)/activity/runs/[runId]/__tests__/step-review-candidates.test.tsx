import {
  ApiError,
  type ApiClient,
  type StepActivity,
  type StepContactCandidates,
  type StepReviewDecisionRequest,
  type StepReviewDecisionResponse,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  permissions: ["workflow:read", "review:resolve"] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { StepReviewPanel } from "../step-review-panel";

const RUN_ID = "run-1";
const STEP_ID = "step-resolve";
const CANDIDATE_A = "aaaaaaaa-1111-4111-8111-00000000abcd";
const CANDIDATE_B = "bbbbbbbb-2222-4222-8222-00000000ef01";

function makeStep(overrides: Partial<StepActivity> & Pick<StepActivity, "id" | "node_id">): StepActivity {
  return {
    node_type: "ResolveContact",
    state: "needs_review",
    attempt_count: 1,
    input_summary: null,
    output_summary: { ambiguous: true, candidate_count: 2, candidates_truncated: false },
    safe_error: null,
    started_at: "2026-12-10T02:00:00Z",
    finished_at: null,
    created_at: "2026-12-09T23:59:00Z",
    updated_at: "2026-12-10T02:00:00Z",
    attempts: [],
    ...overrides,
  };
}

function makeCandidates(overrides: Partial<StepContactCandidates> = {}): StepContactCandidates {
  return {
    candidates: [
      { id: CANDIDATE_A, display_name: "Ada Lovelace", company: "Analytical Engines" },
      { id: CANDIDATE_B, display_name: "Grace Hopper", company: null },
    ],
    candidate_count: 2,
    candidates_truncated: false,
    ...overrides,
  };
}

interface FakeClient {
  client: ApiClient;
  candidateCalls: string[];
  reviewCalls: StepReviewDecisionRequest[];
}

function makeClient(options: {
  candidateResponses?: Array<StepContactCandidates | Error>;
}): FakeClient {
  const candidateCalls: string[] = [];
  const reviewCalls: StepReviewDecisionRequest[] = [];
  const queue = [...(options.candidateResponses ?? [makeCandidates()])];

  const client = {
    getStepContactCandidates: vi.fn(async (runId: string, stepId: string) => {
      candidateCalls.push(`${runId}/${stepId}`);
      const next = queue.length > 1 ? queue.shift() : queue[0];
      if (next instanceof Error) {
        throw next;
      }
      return next;
    }),
    resolveStepReview: vi.fn(
      async (_runId: string, body: StepReviewDecisionRequest): Promise<StepReviewDecisionResponse> => {
        reviewCalls.push(body);
        return {
          run_id: RUN_ID,
          step_run_id: body.step_run_id,
          step_state: "succeeded",
          run_state: "running",
          decided_at: "2026-12-10T02:05:00Z",
        };
      },
    ),
  } as unknown as ApiClient;

  return { client, candidateCalls, reviewCalls };
}

function renderPanel(
  client: ApiClient,
  steps: StepActivity[],
  onResolved: (result: StepReviewDecisionResponse) => void = vi.fn(),
): void {
  render(
    <StepReviewPanel
      runId={RUN_ID}
      steps={steps}
      client={client}
      onResolved={onResolved}
      onRefresh={vi.fn()}
    />,
  );
}

function reviewPanel(): HTMLElement {
  return screen.getByRole("region", { name: "人工复核" });
}

beforeEach(() => {
  mocks.permissions = ["workflow:read", "review:resolve"];
});

describe("候选联系人复核（CF-143）", () => {
  it("模糊 ResolveContact 步骤渲染候选姓名、公司与 id 后缀", async () => {
    const { client } = makeClient({});
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })]);

    const panel = reviewPanel();
    expect(await within(panel).findByText("Ada Lovelace")).toBeInTheDocument();
    expect(within(panel).getByText("Grace Hopper")).toBeInTheDocument();
    expect(within(panel).getByText("Analytical Engines")).toBeInTheDocument();
    expect(within(panel).getByText(`…${CANDIDATE_A.slice(-8)}`)).toBeInTheDocument();

    const continueButton = within(panel).getByRole("button", { name: "继续" });
    expect(continueButton).toBeDisabled();
    await userEvent.click(within(panel).getByRole("radio", { name: /Ada Lovelace/ }));
    expect(continueButton).toBeEnabled();
  });

  it("选中候选后继续提交 resolved_contact_id", async () => {
    const onResolved = vi.fn();
    const { client, reviewCalls } = makeClient({});
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })], onResolved);

    const panel = reviewPanel();
    await within(panel).findByText("Ada Lovelace");
    await userEvent.click(within(panel).getByRole("radio", { name: /Grace Hopper/ }));
    await userEvent.type(within(panel).getByLabelText(/复核理由/), "选格蕾丝");
    await userEvent.click(within(panel).getByRole("button", { name: "继续" }));

    await waitFor(() => expect(reviewCalls).toHaveLength(1));
    expect(reviewCalls[0]).toEqual({
      step_run_id: STEP_ID,
      decision: "continue",
      reason: "选格蕾丝",
      resolved_contact_id: CANDIDATE_B,
    });
    await waitFor(() => expect(onResolved).toHaveBeenCalledTimes(1));
  });

  it("候选被截断时提示显示数量与真实总数", async () => {
    const { client } = makeClient({
      candidateResponses: [
        makeCandidates({
          candidates: [
            { id: CANDIDATE_A, display_name: "Ada Lovelace", company: null },
          ],
          candidate_count: 15,
          candidates_truncated: true,
        }),
      ],
    });
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })]);

    const panel = reviewPanel();
    expect(await within(panel).findByText(/仅显示前 1 个候选，共 15 个/)).toBeInTheDocument();
  });

  it("候选加载失败时显示可读错误并可重试", async () => {
    const { client } = makeClient({
      candidateResponses: [
        new ApiError(500, { status: 500, code: "server_error", detail: "boom" } as never, "GET"),
        makeCandidates(),
      ],
    });
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })]);

    const panel = reviewPanel();
    const alert = await within(panel).findByRole("alert");
    expect(alert).toHaveTextContent("请求失败");
    expect(within(panel).getByRole("button", { name: "继续" })).toBeDisabled();

    await userEvent.click(within(panel).getByRole("button", { name: "重新加载候选联系人" }));
    expect(await within(panel).findByText("Ada Lovelace")).toBeInTheDocument();
    expect(within(panel).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("没有可用候选时禁止继续并给出说明", async () => {
    const { client } = makeClient({
      candidateResponses: [makeCandidates({ candidates: [], candidate_count: 0 })],
    });
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })]);

    const panel = reviewPanel();
    expect(await within(panel).findByText(/没有可用的候选联系人/)).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: "继续" })).toBeDisabled();
  });

  it("非 ResolveContact 步骤不请求候选，且提交不带 resolved_contact_id", async () => {
    const { client, candidateCalls, reviewCalls } = makeClient({});
    const step = makeStep({
      id: "step-human",
      node_id: "check_quality",
      node_type: "human_review",
      output_summary: null,
    });
    renderPanel(client, [step]);

    const panel = reviewPanel();
    await userEvent.type(within(panel).getByLabelText(/复核理由/), "人工确认");
    await userEvent.click(within(panel).getByRole("button", { name: "继续" }));

    await waitFor(() => expect(reviewCalls).toHaveLength(1));
    expect(candidateCalls).toHaveLength(0);
    expect(reviewCalls[0]).toEqual({
      step_run_id: "step-human",
      decision: "continue",
      reason: "人工确认",
    });
    expect(reviewCalls[0]).not.toHaveProperty("resolved_contact_id");
  });

  it("终止分支即使已选中候选也不携带 resolved_contact_id", async () => {
    const { client, reviewCalls } = makeClient({});
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })]);

    const panel = reviewPanel();
    await within(panel).findByText("Ada Lovelace");
    await userEvent.click(within(panel).getByRole("radio", { name: /Ada Lovelace/ }));
    await userEvent.type(within(panel).getByLabelText(/复核理由/), "不合并");
    await userEvent.click(within(panel).getByRole("button", { name: "终止该分支" }));

    await waitFor(() => expect(reviewCalls).toHaveLength(1));
    expect(reviewCalls[0]!.decision).toBe("terminate");
    expect(reviewCalls[0]).not.toHaveProperty("resolved_contact_id");
  });

  it("无 review:resolve 权限时不请求候选，并显示只读提示", async () => {
    mocks.permissions = ["workflow:read"];
    const { client, candidateCalls } = makeClient({});
    renderPanel(client, [makeStep({ id: STEP_ID, node_id: "resolve" })]);

    const panel = reviewPanel();
    expect(within(panel).getByRole("note")).toHaveTextContent("当前角色只能查看");
    expect(within(panel).queryByText("Ada Lovelace")).not.toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: "继续" })).toBeDisabled();
    expect(candidateCalls).toHaveLength(0);
  });
});
