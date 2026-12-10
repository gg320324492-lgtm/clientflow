import { describe, expect, it, vi } from "vitest";

import { buildOverviewSummaryPath, createApiClient } from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("buildOverviewSummaryPath", () => {
  it("返回不含查询串的总览路径", () => {
    expect(buildOverviewSummaryPath()).toBe("/api/v1/overview/summary");
  });
});

describe("ApiClient.getOverviewSummary", () => {
  it("使用 GET、同源相对路径与会话凭据", async () => {
    const summary = {
      total_leads: 3,
      qualification_counts: [
        { state: "not_started", count: 0 },
        { state: "processing", count: 0 },
        { state: "qualified", count: 1 },
        { state: "needs_review", count: 2 },
        { state: "unqualified", count: 0 },
        { state: "error", count: 0 },
      ],
      pending_review_count: 1,
      runs_awaiting_review: 0,
      run_failures_last_24h: 1,
      generated_at: "2026-12-07T12:00:00.123456+00:00",
      window_hours: 24,
    };
    const fetchImpl = vi.fn(async () => jsonResponse(200, summary)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.getOverviewSummary();

    expect(response.total_leads).toBe(3);
    expect(response.window_hours).toBe(24);
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/overview/summary");
    expect(init?.method).toBe("GET");
    expect(init?.credentials).toBe("include");
  });
});
