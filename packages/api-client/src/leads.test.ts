import { describe, expect, it, vi } from "vitest";

import { buildLeadInboxPath, createApiClient } from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("buildLeadInboxPath", () => {
  it("没有参数时返回裸列表路径", () => {
    expect(buildLeadInboxPath()).toBe("/api/v1/leads");
    expect(buildLeadInboxPath({ q: "" })).toBe("/api/v1/leads");
  });

  it("只编码有值的 allowlist 参数", () => {
    const path = buildLeadInboxPath({
      q: "王 小",
      qualification_state: "needs_review",
      created_after: "2026-12-01T00:00:00.000Z",
      limit: 25,
      cursor: "abc+/=",
    });

    const [pathname, query = ""] = path.split("?");
    const params = new URLSearchParams(query);

    expect(pathname).toBe("/api/v1/leads");
    expect(params.get("q")).toBe("王 小");
    expect(params.get("qualification_state")).toBe("needs_review");
    expect(params.get("created_after")).toBe("2026-12-01T00:00:00.000Z");
    expect(params.get("limit")).toBe("25");
    expect(params.get("cursor")).toBe("abc+/=");
    expect(params.has("tenant_id")).toBe(false);
  });
});

describe("ApiClient.listLeads", () => {
  it("使用 GET 与同源相对路径，且携带会话凭据", async () => {
    const page = {
      leads: [],
      next_cursor: "next-1",
      has_more: true,
    };
    const fetchImpl = vi.fn(async () => jsonResponse(200, page)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.listLeads({ q: "acme", limit: 10 });

    expect(response.next_cursor).toBe("next-1");
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/leads?q=acme&limit=10");
    expect(init?.method).toBe("GET");
    expect(init?.credentials).toBe("include");
  });

  it("403 响应保留状态码，供界面区分权限不足", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        type: "about:blank",
        code: "permission_denied",
        detail: "permission denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.listLeads()).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      code: "permission_denied",
    });
  });
});