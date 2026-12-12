import { describe, expect, it, vi } from "vitest";

import { ApiError, buildLeadNotesPath, createApiClient } from "./index";

function jsonResponse(status: number, body: unknown, contentType = "application/json"): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": contentType },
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

describe("线索备注路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildLeadNotesPath("lead-1")).toBe("/api/v1/leads/lead-1/notes");
  });

  it("对线索 ID 做 URL 编码", () => {
    expect(buildLeadNotesPath("lead/with space")).toBe(
      "/api/v1/leads/lead%2Fwith%20space/notes",
    );
  });
});

describe("addLeadNote", () => {
  it("POST 携带请求体与 CSRF，并解析 201 响应", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(201, {
        id: "event-9",
        note: "客户已确认预算",
        occurred_at: "2026-12-13T02:00:00Z",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.addLeadNote("lead-1", { note: "客户已确认预算" });

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/leads/lead-1/notes");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual({ note: "客户已确认预算" });
    expect(response).toEqual({
      id: "event-9",
      note: "客户已确认预算",
      occurred_at: "2026-12-13T02:00:00Z",
    });
  });

  it("404 lead_not_found 抛出带问题码的 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(
        404,
        {
          type: "about:blank",
          title: "Not Found",
          status: 404,
          status_label: "error",
          code: "lead_not_found",
          detail: "Lead not found.",
        },
        "application/problem+json",
      ),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await expect(client.addLeadNote("lead-1", { note: "x" })).rejects.toMatchObject({
      status: 404,
      code: "lead_not_found",
    });
  });

  it("422 invalid_note 抛出 ApiError 并保留问题详情", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(
        422,
        {
          type: "about:blank",
          title: "Unprocessable Entity",
          status: 422,
          status_label: "error",
          code: "invalid_note",
          detail: "A note must contain between 1 and 500 characters.",
        },
        "application/problem+json",
      ),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .addLeadNote("lead-1", { note: "" })
      .catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
    expect((error as ApiError).code).toBe("invalid_note");
  });
});