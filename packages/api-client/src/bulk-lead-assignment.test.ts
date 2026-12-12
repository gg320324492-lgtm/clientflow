import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildBulkLeadAssignmentPath,
  createApiClient,
} from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function problemResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/problem+json" },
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

describe("批量指派路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildBulkLeadAssignmentPath()).toBe("/api/v1/leads/bulk-assignment");
  });
});

describe("assignLeads", () => {
  it("POST 携带请求体与 CSRF，并解析响应", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        requested: 3,
        changed: 2,
        lead_ids: ["lead-1", "lead-2", "lead-3"],
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.assignLeads({
      lead_ids: ["lead-1", "lead-2", "lead-3"],
      assignee_membership_id: "membership-1",
    });

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/leads/bulk-assignment");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual({
      lead_ids: ["lead-1", "lead-2", "lead-3"],
      assignee_membership_id: "membership-1",
    });
    expect(response).toEqual({
      requested: 3,
      changed: 2,
      lead_ids: ["lead-1", "lead-2", "lead-3"],
    });
  });

  it("null 清除负责人", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { requested: 1, changed: 1, lead_ids: ["lead-1"] }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.assignLeads({ lead_ids: ["lead-1"], assignee_membership_id: null });

    const [, init] = recordedCall(fetchImpl);
    expect(JSON.parse(String(init.body))).toEqual({
      lead_ids: ["lead-1"],
      assignee_membership_id: null,
    });
  });

  it("422 以 ApiError 抛出后端问题码", async () => {
    const fetchImpl = vi.fn(async () =>
      problemResponse(422, {
        status: "error",
        code: "invalid_lead_ids",
        detail: "Assign at most 100 leads per call.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await expect(
      client.assignLeads({ lead_ids: ["lead-1"], assignee_membership_id: null }),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      code: "invalid_lead_ids",
    });
    await expect(
      client.assignLeads({ lead_ids: ["lead-1"], assignee_membership_id: null }),
    ).rejects.toBeInstanceOf(ApiError);
  });
});