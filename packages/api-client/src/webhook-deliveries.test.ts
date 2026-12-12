import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildWebhookEndpointDeliveriesPath,
  createApiClient,
} from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function problemBody(status: number, code: string): unknown {
  return {
    title: "Problem",
    status,
    detail: "something went wrong",
    code,
  };
}

function recordedCall(fetchImpl: typeof fetch, index = 0): [string, RequestInit] {
  const call = vi.mocked(fetchImpl).mock.calls[index];
  if (!call) {
    throw new Error(`fetch 未被调用（第 ${index} 次）`);
  }
  const [url, init] = call;
  return [String(url), init ?? {}];
}

function makeDelivery(overrides: Record<string, unknown> = {}) {
  return {
    id: "delivery-1",
    source: "crm-sync",
    source_event_id: "evt-0001",
    identity_mode: "header",
    processing_state: "processed",
    payload_hash: "0123456789abcdef0123456789abcdef",
    lead_id: "lead-1",
    received_at: "2026-12-08T02:00:00Z",
    ...overrides,
  };
}

describe("Webhook 投递记录路径与方法", () => {
  it("与后端路由逐字一致", () => {
    expect(buildWebhookEndpointDeliveriesPath("endpoint-1")).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/deliveries",
    );
    expect(buildWebhookEndpointDeliveriesPath("endpoint-1", { limit: 25 })).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/deliveries?limit=25",
    );
    expect(
      buildWebhookEndpointDeliveriesPath("endpoint-1", {
        limit: 10,
        offset: 20,
        processing_state: "failed",
        lead_id: "lead-9",
      }),
    ).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/deliveries?limit=10&offset=20&processing_state=failed&lead_id=lead-9",
    );
  });

  it("空查询时不附加查询串", () => {
    expect(buildWebhookEndpointDeliveriesPath("ep_1", {})).toBe(
      "/api/v1/webhook-endpoints/ep_1/deliveries",
    );
  });

  it("路径参数做百分号编码", () => {
    expect(buildWebhookEndpointDeliveriesPath("a/b c")).toBe(
      "/api/v1/webhook-endpoints/a%2Fb%20c/deliveries",
    );
  });

  it("读取第一页并原样回传 offset", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        items: [makeDelivery()],
        total: 42,
        limit: 25,
        offset: 0,
      }),
    );
    const client = createApiClient({ fetchImpl });
    const response = await client.listWebhookEndpointDeliveries("endpoint-1");

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/webhook-endpoints/endpoint-1/deliveries");
    expect(init.method).toBe("GET");
    expect(response).toEqual({
      items: [makeDelivery()],
      total: 42,
      limit: 25,
      offset: 0,
    });
  });

  it("过滤参数拼进查询串", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { items: [], total: 0, limit: 50, offset: 10 }),
    );
    const client = createApiClient({ fetchImpl });
    await client.listWebhookEndpointDeliveries("endpoint-1", {
      limit: 50,
      offset: 10,
      processing_state: "received",
      lead_id: "lead-2",
    });

    const [url] = recordedCall(fetchImpl);
    expect(url).toBe(
      "/api/v1/webhook-endpoints/endpoint-1/deliveries?limit=50&offset=10&processing_state=received&lead_id=lead-2",
    );
  });

  it("未知端点渲染 404 problem-details", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(404, problemBody(404, "endpoint_not_found")),
    );
    const client = createApiClient({ fetchImpl });
    await expect(
      client.listWebhookEndpointDeliveries("missing"),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      code: "endpoint_not_found",
    });
  });

  it("缺 integration:read 渲染 403 problem-details", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, problemBody(403, "permission_denied")),
    );
    const client = createApiClient({ fetchImpl });
    await expect(
      client.listWebhookEndpointDeliveries("endpoint-1"),
    ).rejects.toBeInstanceOf(ApiError);
  });

  it("limit 越界渲染 422 problem-details", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(422, problemBody(422, "validation_error")),
    );
    const client = createApiClient({ fetchImpl });
    await expect(
      client.listWebhookEndpointDeliveries("endpoint-1", { limit: 101 }),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      code: "validation_error",
    });
  });

  it("响应只含运维字段，不含任何负载引用", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        items: [makeDelivery()],
        total: 1,
        limit: 25,
        offset: 0,
      }),
    );
    const client = createApiClient({ fetchImpl });
    const response = await client.listWebhookEndpointDeliveries("ep_1");
    expect(Object.keys(response.items[0]!).sort()).toEqual(
      [
        "id",
        "source",
        "source_event_id",
        "identity_mode",
        "processing_state",
        "payload_hash",
        "lead_id",
        "received_at",
      ].sort(),
    );
  });
});
