import { describe, expect, it, vi } from "vitest";

import {
  buildReviewOverridePath,
  buildReviewQueuePath,
  createApiClient,
} from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("buildReviewQueuePath", () => {
  it("没有参数时返回裸队列路径", () => {
    expect(buildReviewQueuePath()).toBe("/api/v1/reviews/queue");
    expect(buildReviewQueuePath({ source: "", offset: 0 })).toBe(
      "/api/v1/reviews/queue",
    );
  });

  it("只编码有值的 allowlist 参数且不含 tenant_id", () => {
    const path = buildReviewQueuePath({
      limit: 25,
      offset: 50,
      source: "website",
      entered_after: "2026-12-01T00:00:00.000Z",
      entered_before: "2026-12-08T00:00:00.000Z",
    });

    const [pathname, query = ""] = path.split("?");
    const params = new URLSearchParams(query);

    expect(pathname).toBe("/api/v1/reviews/queue");
    expect(params.get("limit")).toBe("25");
    expect(params.get("offset")).toBe("50");
    expect(params.get("source")).toBe("website");
    expect(params.get("entered_after")).toBe("2026-12-01T00:00:00.000Z");
    expect(params.get("entered_before")).toBe("2026-12-08T00:00:00.000Z");
    expect(params.has("tenant_id")).toBe(false);
  });
});

describe("buildReviewOverridePath", () => {
  it("对决策 ID 做路径编码", () => {
    expect(buildReviewOverridePath("abc/def")).toBe(
      "/api/v1/reviews/abc%2Fdef/override",
    );
  });
});

describe("ApiClient.listReviewQueue", () => {
  it("使用 GET、同源相对路径与会话凭据", async () => {
    const page = { items: [], total: 0, limit: 25, offset: 0 };
    const fetchImpl = vi.fn(async () => jsonResponse(200, page)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.listReviewQueue({ source: "website", limit: 25 });

    expect(response.total).toBe(0);
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/reviews/queue?limit=25&source=website");
    expect(init?.method).toBe("GET");
    expect(init?.credentials).toBe("include");
  });
});

describe("ApiClient.overrideReview", () => {
  it("POST JSON 请求体并携带 CSRF 头", async () => {
    const record = {
      id: "resolution-1",
      lead_id: "lead-1",
      routing_decision_id: "decision-1",
      actor_membership_id: "membership-1",
      original_outcome: "needs_review",
      outcome: "qualified",
      reason: "确认符合企业版资格",
      created_at: "2026-12-07T03:00:00Z",
    };
    const fetchImpl = vi.fn(async () => jsonResponse(201, record)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.overrideReview("decision-1", {
      outcome: "qualified",
      reason: "确认符合企业版资格",
    });

    expect(response.id).toBe("resolution-1");
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/reviews/decision-1/override");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("token");
    expect(JSON.parse(String(init?.body))).toEqual({
      outcome: "qualified",
      reason: "确认符合企业版资格",
    });
  });
});