import { describe, expect, it, vi } from "vitest";

import {
  buildLeadActivityPath,
  buildLeadDetailPath,
  buildLeadQualificationRetryPath,
  createApiClient,
} from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("buildLeadDetailPath", () => {
  it("对线索 id 做 URL 编码", () => {
    expect(buildLeadDetailPath("lead/1?x")).toBe("/api/v1/leads/lead%2F1%3Fx");
  });
});

describe("buildLeadActivityPath", () => {
  it("没有参数时返回裸时间线路径", () => {
    expect(buildLeadActivityPath("lead-1")).toBe(
      "/api/v1/leads/lead-1/activity",
    );
  });

  it("只编码有值的游标与页大小，且从不携带 tenant_id", () => {
    const path = buildLeadActivityPath("lead-1", {
      cursor: "abc+/=",
      limit: 20,
    });
    const [pathname, query = ""] = path.split("?");
    const params = new URLSearchParams(query);

    expect(pathname).toBe("/api/v1/leads/lead-1/activity");
    expect(params.get("cursor")).toBe("abc+/=");
    expect(params.get("limit")).toBe("20");
    expect(params.has("tenant_id")).toBe(false);
  });
});

describe("ApiClient.getLead", () => {
  it("使用 GET 与同源相对路径，且携带会话凭据", async () => {
    const detail = {
      lead: { id: "lead-1" },
      contact: { id: "contact-1" },
      latest_extraction: null,
      latest_routing: null,
      latest_review: null,
      crm_write: null,
    };
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, detail),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.getLead("lead-1");

    expect(response.lead.id).toBe("lead-1");
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/leads/lead-1");
    expect(init?.method).toBe("GET");
    expect(init?.credentials).toBe("include");
  });
});

describe("buildLeadQualificationRetryPath", () => {
  it("对线索 id 做 URL 编码并拼接重试路径", () => {
    expect(buildLeadQualificationRetryPath("lead/1?x")).toBe(
      "/api/v1/leads/lead%2F1%3Fx/qualification/retry",
    );
  });
});

describe("ApiClient.retryLeadQualification", () => {
  it("使用 POST、同源相对路径，并在有 CSRF cookie 时带上请求头", async () => {
    const response = {
      status: "reactivated",
      lead_id: "lead-1",
      job_id: "job-1",
    };
    const fetchImpl = vi.fn(async () => jsonResponse(202, response)) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token-abc; other=1",
    });

    const result = await client.retryLeadQualification("lead-1");

    expect(result.status).toBe("reactivated");
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/leads/lead-1/qualification/retry");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    const headers = init?.headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("token-abc");
    expect(headers.get("Accept")).toBe("application/json");
    expect(init?.body).toBeUndefined();
  });
});

describe("ApiClient.listLeadActivity", () => {
  it("原样回传游标并为下一页请求", async () => {
    const page = {
      lead_id: "lead-1",
      events: [],
      next_cursor: "next-2",
      has_more: true,
    };
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, page),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.listLeadActivity("lead-1", {
      cursor: "next-1",
      limit: 25,
    });

    expect(response.next_cursor).toBe("next-2");
    const [url] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/leads/lead-1/activity?cursor=next-1&limit=25");
  });
});
