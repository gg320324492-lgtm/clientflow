import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildWebhookEndpointPath,
  buildWebhookEndpointsPath,
  buildWebhookEndpointRevokePath,
  buildWebhookEndpointRotateSecretPath,
  buildWebhookEndpointTestPath,
  buildWebhookEndpointWorkflowBindingPath,
  createApiClient,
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

const fakeSecret = "fake-secret-not-a-real-credential-0003";

function makeEndpoint(overrides: Record<string, unknown> = {}) {
  return {
    id: "endpoint-1",
    source: "crm-sync",
    endpoint_key: "whk_0001example",
    auth_mode: "bearer_token",
    idempotency_mode: "header",
    source_event_id_path: null,
    workflow_definition_id: null,
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    rotated_at: null,
    revoked_at: null,
    last_tested_at: null,
    production_ready: false,
    readiness_blockers: ["never_tested"],
    ...overrides,
  };
}

describe("Webhook 端点路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildWebhookEndpointsPath()).toBe("/api/v1/webhook-endpoints");
    expect(buildWebhookEndpointPath("endpoint-1")).toBe("/api/v1/webhook-endpoints/endpoint-1");
    expect(buildWebhookEndpointWorkflowBindingPath("endpoint-1")).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/workflow-binding",
    );
    expect(buildWebhookEndpointRotateSecretPath("endpoint-1")).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/rotate-secret",
    );
    expect(buildWebhookEndpointRevokePath("endpoint-1")).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/revoke",
    );
    expect(buildWebhookEndpointTestPath("endpoint-1")).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/test",
    );
  });

  it("对路径参数做百分号编码", () => {
    expect(buildWebhookEndpointPath("a/b c")).toBe("/api/v1/webhook-endpoints/a%2Fb%20c");
    expect(buildWebhookEndpointWorkflowBindingPath("a/b c")).toBe(
      "/api/v1/webhook-endpoints/a%2Fb%20c/workflow-binding",
    );
    expect(buildWebhookEndpointRevokePath("a/b c")).toBe(
      "/api/v1/webhook-endpoints/a%2Fb%20c/revoke",
    );
  });
});

describe("Webhook 端点 ApiClient 方法", () => {
  it("列表读取使用 GET 且不带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { items: [makeEndpoint()] })) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.listWebhookEndpoints();

    const [url, init] = recordedCall(fetchImpl, 0);
    expect(url).toBe("/api/v1/webhook-endpoints");
    expect(init.method).toBe("GET");
    expect(init.body).toBeUndefined();
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBeNull();
    expect(new Headers(init.headers).get("Accept")).toBe("application/json");
    expect(response.items).toHaveLength(1);
    expect(response.items[0]).toMatchObject({ id: "endpoint-1", source: "crm-sync" });
  });

  it("创建把完整请求体放进 JSON 并携带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(201, {
        ...makeEndpoint({
          id: "endpoint-2",
          auth_mode: "hmac_sha256",
          idempotency_mode: "payload_field",
          source_event_id_path: "event.id",
          workflow_definition_id: "wf-1",
        }),
        secret: fakeSecret,
        secret_shown_once: true,
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const created = await client.createWebhookEndpoint({
      source: "crm-sync",
      auth_mode: "hmac_sha256",
      idempotency_mode: "payload_field",
      source_event_id_path: "event.id",
      workflow_definition_id: "wf-1",
    });

    const [url, init] = recordedCall(fetchImpl, 0);
    expect(url).toBe("/api/v1/webhook-endpoints");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual({
      source: "crm-sync",
      auth_mode: "hmac_sha256",
      idempotency_mode: "payload_field",
      source_event_id_path: "event.id",
      workflow_definition_id: "wf-1",
    });
    expect(created).toMatchObject({
      id: "endpoint-2",
      auth_mode: "hmac_sha256",
      secret: fakeSecret,
      secret_shown_once: true,
    });
  });

  it("绑定工作流使用 PATCH，null 表示解绑", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, makeEndpoint({ workflow_definition_id: "wf-1" }))) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.bindWebhookEndpointWorkflow("endpoint-1", { workflow_definition_id: "wf-1" });
    await client.bindWebhookEndpointWorkflow("endpoint-1", {
      workflow_definition_id: null,
    });

    expect(vi.mocked(fetchImpl).mock.calls.map(([url]) => String(url))).toEqual([
      "/api/v1/webhook-endpoints/endpoint-1/workflow-binding",
      "/api/v1/webhook-endpoints/endpoint-1/workflow-binding",
    ]);
    const [, bindInit] = recordedCall(fetchImpl, 0);
    expect(bindInit.method).toBe("PATCH");
    expect(new Headers(bindInit.headers).get("X-CSRF-Token")).toBe("token");
    expect(JSON.parse(String(bindInit.body))).toEqual({ workflow_definition_id: "wf-1" });
    const [, unbindInit] = recordedCall(fetchImpl, 1);
    expect(JSON.parse(String(unbindInit.body))).toEqual({ workflow_definition_id: null });
  });

  it("轮换把 overlap_seconds 放进请求体，可整体省略", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        endpoint: makeEndpoint({ rotated_at: "2026-12-07T02:00:00Z" }),
        secret: fakeSecret,
        secret_shown_once: true,
        previous_secret_expires_at: null,
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const rotated = await client.rotateWebhookEndpointSecret("endpoint-1", { overlap_seconds: 300 });
    const omitted = await client.rotateWebhookEndpointSecret("endpoint-2");

    const [url, init] = recordedCall(fetchImpl, 0);
    expect(url).toBe("/api/v1/webhook-endpoints/endpoint-1/rotate-secret");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(JSON.parse(String(init.body))).toEqual({ overlap_seconds: 300 });
    expect(rotated).toMatchObject({
      endpoint: makeEndpoint({ rotated_at: "2026-12-07T02:00:00Z" }),
      secret: fakeSecret,
      previous_secret_expires_at: null,
    });

    const [omittedUrl, omittedInit] = recordedCall(fetchImpl, 1);
    expect(omittedUrl).toBe("/api/v1/webhook-endpoints/endpoint-2/rotate-secret");
    expect(omittedInit.method).toBe("POST");
    // 后端把整个请求体当作可选；省略时不发送任何 body。
    expect(omittedInit.body).toBeUndefined();
  });

  it("撤销与自测使用 POST 且不带请求体", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, {})) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.revokeWebhookEndpoint("endpoint-1");
    await client.testWebhookEndpoint("endpoint-1");

    expect(vi.mocked(fetchImpl).mock.calls.map(([url]) => String(url))).toEqual([
      "/api/v1/webhook-endpoints/endpoint-1/revoke",
      "/api/v1/webhook-endpoints/endpoint-1/test",
    ]);
    const [, revokeInit] = recordedCall(fetchImpl, 0);
    const [, testInit] = recordedCall(fetchImpl, 1);
    expect(revokeInit.method).toBe("POST");
    expect(revokeInit.body).toBeUndefined();
    expect(new Headers(revokeInit.headers).get("X-CSRF-Token")).toBe("token");
    expect(testInit.method).toBe("POST");
    expect(testInit.body).toBeUndefined();
  });

  it("自测解析合成证据字段", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        endpoint: makeEndpoint({ last_tested_at: "2026-12-07T02:00:00Z" }),
        test_event_id: "evt-test-1",
        identity_mode: "header",
        event_identity_present: true,
        replay_check_passed: true,
        outbound_suppressed: true,
        production_ready: true,
        readiness_blockers: [],
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const result = await client.testWebhookEndpoint("endpoint-1");

    expect(result).toMatchObject({
      test_event_id: "evt-test-1",
      identity_mode: "header",
      event_identity_present: true,
      replay_check_passed: true,
      outbound_suppressed: true,
      production_ready: true,
      readiness_blockers: [],
    });
  });

  it("服务端 403 抛出可判定的 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        title: "Forbidden",
        status: 403,
        detail: "integration:manage is required",
        code: "permission_denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .revokeWebhookEndpoint("endpoint-1")
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(403);
    expect((error as ApiError).isForbidden).toBe(true);
    expect((error as ApiError).code).toBe("permission_denied");
    expect((error as ApiError).problem?.detail).toBe("integration:manage is required");
  });
});
