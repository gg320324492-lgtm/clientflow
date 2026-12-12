import { describe, expect, it, vi } from "vitest";

import { ApiError, buildLeadAssignmentPath, createApiClient } from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function recordedCall(fetchImpl: typeof fetch, index = 0): [string, RequestInit] {
  const call = vi.mocked(fetchImpl).mock.calls[index];
  if (!call) {
    throw new Error(`fetch 未被调用（第 ${index} 次）`);
  }
  const [url, init] = call;
  return [String(url), init ?? {}];
}

describe("线索指派路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildLeadAssignmentPath("lead-1")).toBe("/api/v1/leads/lead-1/assignment");
  });
});

describe("assignLead", () => {
  it("PATCH 携带请求体与 CSRF，并解析响应", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        lead_id: "lead-1",
        assigned_membership_id: "membership-1",
        changed: true,
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.assignLead("lead-1", {
      assignee_membership_id: "membership-1",
    });

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/leads/lead-1/assignment");
    expect(init.method).toBe("PATCH");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual({
      assignee_membership_id: "membership-1",
    });
    expect(response).toEqual({
      lead_id: "lead-1",
      assigned_membership_id: "membership-1",
      changed: true,
    });
  });

  it("null 清除负责人", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        lead_id: "lead-1",
        assigned_membership_id: null,
        changed: true,
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.assignLead("lead-1", { assignee_membership_id: null });

    const [, init] = recordedCall(fetchImpl);
    expect(JSON.parse(String(init.body))).toEqual({ assignee_membership_id: null });
  });

  it("未知负责人映射为可判定的 404 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(404, {
        status: "error",
        code: "assignee_not_found",
        detail: "The assignee was not found in this workspace.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .assignLead("lead-1", { assignee_membership_id: "missing" })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(404);
    expect((error as ApiError).code).toBe("assignee_not_found");
  });

  it("inactive 负责人映射为 422", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(422, {
        status: "error",
        code: "assignee_inactive",
        detail: "Only an active member can own a lead.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .assignLead("lead-1", { assignee_membership_id: "suspended" })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
    expect((error as ApiError).code).toBe("assignee_inactive");
  });
});
