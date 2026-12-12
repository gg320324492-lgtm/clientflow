import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildQualificationSettingsPath,
  createApiClient,
  type QualificationSettingsResponse,
} from "./index";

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

function makeSettings(): QualificationSettingsResponse {
  return {
    default_routing_version: "lead_routing.v1",
    policies: [
      {
        routing_version: "lead_routing.v1",
        field_thresholds: [
          { field: "contact_name", min_confidence: 0.6 },
          { field: "company", min_confidence: 0.6 },
          { field: "intent", min_confidence: 0.6 },
        ],
        overall_confidence_threshold: 0.6,
        outcome_routes: [
          { qualification_outcome: "qualified", routing_outcome: "auto_qualified" },
          {
            qualification_outcome: "not_qualified",
            routing_outcome: "auto_rejected",
          },
        ],
      },
    ],
  };
}

describe("资格规则路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildQualificationSettingsPath()).toBe(
      "/api/v1/settings/qualification",
    );
  });
});

describe("getQualificationSettings", () => {
  it("GET 不携带 CSRF 并解析版本、阈值与结果路由", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, makeSettings()),
    ) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token",
    });

    const response = await client.getQualificationSettings();

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/qualification");
    expect(init.method ?? "GET").toBe("GET");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBeNull();
    expect(response.default_routing_version).toBe("lead_routing.v1");
    expect(response.policies).toHaveLength(1);
    expect(response.policies[0]?.field_thresholds).toHaveLength(3);
    expect(response.policies[0]?.outcome_routes).toEqual([
      { qualification_outcome: "qualified", routing_outcome: "auto_qualified" },
      { qualification_outcome: "not_qualified", routing_outcome: "auto_rejected" },
    ]);
  });

  it("403 时抛出 ApiError 并保留状态码", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        type: "about:blank",
        title: "Forbidden",
        status: 403,
        code: "permission_denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token",
    });

    const error = await client.getQualificationSettings().catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(403);
  });
});
