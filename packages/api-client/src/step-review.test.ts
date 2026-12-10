import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildResolveStepReviewPath,
  buildStepCandidatesPath,
  createApiClient,
} from "./index";

function jsonResponse(status: number, body: unknown, contentType = "application/json"): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": contentType },
  });
}

describe("buildResolveStepReviewPath", () => {
  it("拼出 /api/v1/runs/{run_id}/review", () => {
    expect(buildResolveStepReviewPath("run-1")).toBe("/api/v1/runs/run-1/review");
  });

  it("对运行 ID 做路径编码", () => {
    expect(buildResolveStepReviewPath("a/b c")).toBe("/api/v1/runs/a%2Fb%20c/review");
  });
});

describe("ApiClient.resolveStepReview", () => {
  it("向 /api/v1/runs/{run_id}/review 发 POST，带会话凭据、CSRF 头与 JSON body", async () => {
    const response = {
      run_id: "run-1",
      step_run_id: "step-1",
      step_state: "succeeded",
      run_state: "running",
      decided_at: "2026-12-10T02:00:00Z",
    };
    const fetchImpl = vi.fn(async () => jsonResponse(200, response)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=secret" });

    const result = await client.resolveStepReview("run-1", {
      step_run_id: "step-1",
      decision: "continue",
      reason: "人工确认可以继续",
    });

    expect(result).toEqual(response);
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/runs/run-1/review");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    const headers = new Headers(init?.headers);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("X-CSRF-Token")).toBe("secret");
    expect(JSON.parse(String(init?.body))).toEqual({
      step_run_id: "step-1",
      decision: "continue",
      reason: "人工确认可以继续",
    });
  });

  it("terminate 结论原样发送，不改写成 continue", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "run-1",
        step_run_id: "step-1",
        step_state: "permanently_failed",
        run_state: "running",
        decided_at: "2026-12-10T02:00:00Z",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await client.resolveStepReview("run-1", {
      step_run_id: "step-1",
      decision: "terminate",
      reason: "结果不可接受",
    });

    const [, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(JSON.parse(String(init?.body))).toEqual({
      step_run_id: "step-1",
      decision: "terminate",
      reason: "结果不可接受",
    });
  });

  it("运行 ID 含斜杠时请求路径保持编码", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "a/b",
        step_run_id: "step-1",
        step_state: "succeeded",
        run_state: "running",
        decided_at: "2026-12-10T02:00:00Z",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await client.resolveStepReview("a/b", {
      step_run_id: "step-1",
      decision: "continue",
      reason: "继续",
    });

    expect(vi.mocked(fetchImpl).mock.calls[0]![0]).toBe("/api/v1/runs/a%2Fb/review");
  });

  it("步骤已被处理时抛出带 problem-details 的 409 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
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
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const error = await client
      .resolveStepReview("run-1", {
        step_run_id: "step-1",
        decision: "continue",
        reason: "继续",
      })
      .catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(409);
    expect(apiError.code).toBe("invalid_step_transition");
    expect(apiError.problem?.detail).toBe("Step cannot move from succeeded to succeeded.");
  });

  it("权限不足时抛出 403 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(
        403,
        {
          status: 403,
          code: "permission_denied",
          detail: "review:resolve permission is required.",
        },
        "application/problem+json",
      ),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(
      client.resolveStepReview("run-1", {
        step_run_id: "step-1",
        decision: "continue",
        reason: "继续",
      }),
    ).rejects.toMatchObject({ name: "ApiError", status: 403, code: "permission_denied" });
  });

  it("continue 携带 resolved_contact_id 时原样发送", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "run-1",
        step_run_id: "step-1",
        step_state: "succeeded",
        run_state: "running",
        decided_at: "2026-12-10T02:00:00Z",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await client.resolveStepReview("run-1", {
      step_run_id: "step-1",
      decision: "continue",
      reason: "选这个联系人",
      resolved_contact_id: "contact-1",
    });

    const [, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(JSON.parse(String(init?.body))).toEqual({
      step_run_id: "step-1",
      decision: "continue",
      reason: "选这个联系人",
      resolved_contact_id: "contact-1",
    });
  });
});

describe("buildStepCandidatesPath", () => {
  it("拼出 /api/v1/runs/{run_id}/steps/{step_run_id}/candidates 并编码两个 id", () => {
    expect(buildStepCandidatesPath("run-1", "step 2/x")).toBe(
      "/api/v1/runs/run-1/steps/step%202%2Fx/candidates",
    );
  });
});

describe("ApiClient.getStepContactCandidates", () => {
  it("GET 候选联系人并原样返回响应", async () => {
    const response = {
      candidates: [
        { id: "contact-1", display_name: "Ada Lovelace", company: "Analytical Engines" },
        { id: "contact-2", display_name: "Grace Hopper", company: null },
      ],
      candidate_count: 2,
      candidates_truncated: false,
    };
    const fetchImpl = vi.fn(async () => jsonResponse(200, response)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const result = await client.getStepContactCandidates("run-1", "step-1");

    expect(result).toEqual(response);
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/runs/run-1/steps/step-1/candidates");
    expect(init?.method ?? "GET").toBe("GET");
    expect(init?.credentials).toBe("include");
  });
});
