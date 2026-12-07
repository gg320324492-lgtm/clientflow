import { describe, expect, it, vi } from "vitest";

import {
  buildActivityFeedPath,
  buildRetryPreviewPath,
  buildRunActivityPath,
  createApiClient,
} from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("buildActivityFeedPath", () => {
  it("没有参数时返回裸列表路径", () => {
    expect(buildActivityFeedPath()).toBe("/api/v1/activity/runs");
    expect(buildActivityFeedPath({ state: "" })).toBe("/api/v1/activity/runs");
  });

  it("只编码有值的 allowlist 参数，且没有 tenant_id", () => {
    const path = buildActivityFeedPath({
      state: "permanently_failed",
      source: "event",
      error_code: "provider_timeout",
      started_after: "2026-12-01T00:00:00.000Z",
      started_before: "2026-12-02T00:00:00.000Z",
      cursor: "abc+/=",
      limit: 25,
    });

    const [pathname, query = ""] = path.split("?");
    const params = new URLSearchParams(query);

    expect(pathname).toBe("/api/v1/activity/runs");
    expect(params.get("state")).toBe("permanently_failed");
    expect(params.get("source")).toBe("event");
    expect(params.get("error_code")).toBe("provider_timeout");
    expect(params.get("started_after")).toBe("2026-12-01T00:00:00.000Z");
    expect(params.get("started_before")).toBe("2026-12-02T00:00:00.000Z");
    expect(params.get("cursor")).toBe("abc+/=");
    expect(params.get("limit")).toBe("25");
    expect(params.has("tenant_id")).toBe(false);
  });
});

describe("运行详情与重试预览路径", () => {
  it("转义 run id", () => {
    expect(buildRunActivityPath("run/1")).toBe("/api/v1/activity/runs/run%2F1");
    expect(buildRetryPreviewPath("run/1")).toBe("/api/v1/runs/run%2F1/retry-preview");
  });
});

describe("ApiClient 活动方法", () => {
  it("listActivityRuns 使用 GET 与同源相对路径", async () => {
    const page = { items: [], next_cursor: "next-1" };
    const fetchImpl = vi.fn(async () => jsonResponse(200, page)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.listActivityRuns({ state: "running", limit: 10 });

    expect(response.next_cursor).toBe("next-1");
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/activity/runs?state=running&limit=10");
    expect(init?.method).toBe("GET");
    expect(init?.credentials).toBe("include");
  });

  it("getRunActivity 401 保留状态码，供界面跳转登录", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(401, { type: "about:blank", code: "unauthenticated" }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.getRunActivity("run-1")).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
    });
  });

  it("previewRetry 是 POST，带 CSRF 头与请求体，但路径是只读预览", async () => {
    const preview = {
      run_id: "run-1",
      run_state: "retryable_failed",
      policy: {
        max_attempts: 5,
        base_delay_seconds: 30,
        multiplier: 2,
        max_delay_seconds: 600,
        jitter_ratio: 0.2,
      },
      items: [],
      generated_at: "2026-12-07T00:00:00Z",
    };
    const fetchImpl = vi.fn(async () => jsonResponse(200, preview)) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token-1",
    });

    const response = await client.previewRetry("run-1", { step_run_id: "step-1" });

    expect(response.run_state).toBe("retryable_failed");
    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/api/v1/runs/run-1/retry-preview");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("token-1");
    expect(init?.body).toBe(JSON.stringify({ step_run_id: "step-1" }));
  });

  it("previewRetry 403 原样暴露权限错误", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        type: "about:blank",
        code: "permission_denied",
        detail: "permission denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.previewRetry("run-1")).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      code: "permission_denied",
    });
  });
});
