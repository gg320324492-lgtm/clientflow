import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildEmergencyOutboundPausePath,
  buildEmergencyOutboundResumePath,
  buildWorkflowPath,
  buildWorkflowPausePath,
  buildWorkflowResumePath,
  buildWorkflowsPath,
  createApiClient,
} from "./index";
import type { WorkflowDefinitionStatus } from "./index";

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

/* 明显的假值：不指向任何真实租户、真实成员或真实客户。 */
const FAKE_WORKFLOW = {
  id: "wf-1",
  key: "lead_followup",
  name: "线索跟进",
  status: "active",
  active_version_id: "wfv-2",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-07T00:00:00Z",
};

const FAKE_PAUSE_STATE = {
  paused: false,
  reason: null,
  changed_at: null,
  changed_by_membership_id: null,
};

describe("自动化路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildWorkflowsPath()).toBe("/api/v1/workflows");
    expect(buildWorkflowPath("wf-1")).toBe("/api/v1/workflows/wf-1");
    expect(buildWorkflowPausePath("wf-1")).toBe("/api/v1/workflows/wf-1/pause");
    expect(buildWorkflowResumePath("wf-1")).toBe("/api/v1/workflows/wf-1/resume");
    expect(buildEmergencyOutboundPausePath()).toBe(
      "/api/v1/settings/outbound/emergency-pause",
    );
    expect(buildEmergencyOutboundResumePath()).toBe(
      "/api/v1/settings/outbound/emergency-pause",
    );
  });

  it("只编码有值的查询参数，且没有 tenant_id", () => {
    expect(buildWorkflowsPath({ status: "paused", limit: 50 })).toBe(
      "/api/v1/workflows?status=paused&limit=50",
    );
    expect(buildWorkflowsPath({ limit: 50 })).toBe("/api/v1/workflows?limit=50");
    expect(buildWorkflowsPath({})).toBe("/api/v1/workflows");
    /* 空字符串在类型上不是合法状态，这里只为验证构造器不会发送空值。 */
    expect(buildWorkflowsPath({ status: "" as WorkflowDefinitionStatus })).toBe(
      "/api/v1/workflows",
    );
    expect(buildEmergencyOutboundResumePath("供应商维护窗口")).toBe(
      "/api/v1/settings/outbound/emergency-pause?reason=%E4%BE%9B%E5%BA%94%E5%95%86%E7%BB%B4%E6%8A%A4%E7%AA%97%E5%8F%A3",
    );
    expect(buildEmergencyOutboundResumePath("")).toBe(
      "/api/v1/settings/outbound/emergency-pause",
    );
  });

  it("转义路径参数", () => {
    expect(buildWorkflowPath("wf/1")).toBe("/api/v1/workflows/wf%2F1");
    expect(buildWorkflowPausePath("wf/1")).toBe("/api/v1/workflows/wf%2F1/pause");
    expect(buildWorkflowResumePath("wf/1")).toBe("/api/v1/workflows/wf%2F1/resume");
  });

  it("自动化暂停与紧急出站暂停的路径互不相干", () => {
    expect(buildWorkflowPausePath("wf-1")).not.toBe(buildEmergencyOutboundPausePath());
    expect(buildWorkflowResumePath("wf-1")).not.toBe(buildEmergencyOutboundResumePath());
  });
});

describe("ApiClient 自动化方法", () => {
  it("listWorkflows 使用 GET 与同源相对路径", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, [FAKE_WORKFLOW]),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.listWorkflows({ status: "active" });

    expect(response).toEqual([FAKE_WORKFLOW]);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows?status=active");
    expect(init.method).toBe("GET");
    expect(init.credentials).toBe("include");
    expect(init.body).toBeUndefined();
  });

  it("getWorkflow 取单个定义的版本历史与活动版本", async () => {
    const detail = { ...FAKE_WORKFLOW, versions: [], active_version: null };
    const fetchImpl = vi.fn(async () => jsonResponse(200, detail)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const response = await client.getWorkflow("wf-1");

    expect(response.versions).toEqual([]);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1");
    expect(init.method).toBe("GET");
  });

  it("pauseWorkflow 是 POST，带 CSRF 头但没有请求体", async () => {
    const paused = { ...FAKE_WORKFLOW, status: "paused" };
    const fetchImpl = vi.fn(async () => jsonResponse(200, paused)) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token-1",
    });

    const response = await client.pauseWorkflow("wf-1");

    expect(response.status).toBe("paused");
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/pause");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token-1");
    expect(init.body).toBeUndefined();
  });

  it("resumeWorkflow 是 POST 到独立的恢复路径", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, FAKE_WORKFLOW),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await client.resumeWorkflow("wf-1");

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/resume");
    expect(init.method).toBe("POST");
  });

  it("pauseWorkflow 403 原样暴露权限错误", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        type: "about:blank",
        code: "permission_denied",
        detail: "permission denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const error = await client.pauseWorkflow("wf-1").catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 403, code: "permission_denied" });
  });
});

describe("ApiClient 紧急出站暂停方法", () => {
  it("getEmergencyOutboundPause 使用 GET，不带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, FAKE_PAUSE_STATE),
    ) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token-1",
    });

    const response = await client.getEmergencyOutboundPause();

    expect(response.paused).toBe(false);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/outbound/emergency-pause");
    expect(init.method).toBe("GET");
    expect(new Headers(init.headers).has("X-CSRF-Token")).toBe(false);
  });

  it("pauseOutbound 是 POST，原因进入请求体", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { ...FAKE_PAUSE_STATE, paused: true, reason: "供应商故障" }),
    ) as unknown as typeof fetch;
    const client = createApiClient({
      fetchImpl,
      cookieReader: () => "cf_csrf=token-1",
    });

    const response = await client.pauseOutbound({ reason: "供应商故障" });

    expect(response.paused).toBe(true);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/outbound/emergency-pause");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token-1");
    expect(init.body).toBe(JSON.stringify({ reason: "供应商故障" }));
  });

  it("resumeOutbound 是 DELETE，原因作为查询参数", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, FAKE_PAUSE_STATE),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await client.resumeOutbound("已恢复");

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/outbound/emergency-pause?reason=%E5%B7%B2%E6%81%A2%E5%A4%8D");
    expect(init.method).toBe("DELETE");
    expect(init.body).toBeUndefined();
  });

  it("读取紧急暂停状态 403 原样暴露权限错误", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        type: "about:blank",
        code: "permission_denied",
        detail: "permission denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.getEmergencyOutboundPause()).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      code: "permission_denied",
    });
  });

  it("发起紧急暂停 403 原样暴露权限错误", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        type: "about:blank",
        code: "permission_denied",
        detail: "permission denied",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.pauseOutbound({ reason: "供应商故障" })).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      code: "permission_denied",
    });
  });
});
