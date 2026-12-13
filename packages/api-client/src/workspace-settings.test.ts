import { describe, expect, it, vi } from "vitest";

import { ApiError, buildWorkspaceSettingsPath, createApiClient } from "./index";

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

const BUSINESS_HOURS = {
  monday: { open: "09:00", close: "18:00" },
  tuesday: { open: "09:00", close: "18:00" },
  wednesday: { open: "09:00", close: "18:00" },
  thursday: { open: "09:00", close: "18:00" },
  friday: { open: "09:00", close: "18:00" },
  saturday: null,
  sunday: null,
};

function makeWorkspace() {
  return {
    id: "tenant-1",
    name: "Pilot Workspace",
    slug: "pilot-workspace",
    timezone: "UTC",
    locale: "en",
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    business_hours: null,
  };
}

describe("工作区设置路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildWorkspaceSettingsPath()).toBe("/api/v1/settings/workspace");
  });
});

describe("工作区设置方法", () => {
  it("GET 不携带 CSRF 并解析读模型", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, makeWorkspace()),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.getWorkspaceSettings();

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/workspace");
    expect(init.method ?? "GET").toBe("GET");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBeNull();
    expect(response.name).toBe("Pilot Workspace");
    expect(response.slug).toBe("pilot-workspace");
    expect(response.status).toBe("active");
  });

  it("PATCH 携带 CSRF 与请求体", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        ...makeWorkspace(),
        name: "Renamed Workspace",
        timezone: "Asia/Shanghai",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.updateWorkspaceSettings({
      name: "Renamed Workspace",
      timezone: "Asia/Shanghai",
    });

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/workspace");
    expect(init.method).toBe("PATCH");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual({
      name: "Renamed Workspace",
      timezone: "Asia/Shanghai",
    });
    expect(response.name).toBe("Renamed Workspace");
  });

  it("额外字段的 422 映射为可判定的 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(422, {
        status: "error",
        code: "validation_error",
        detail: "Extra inputs are not permitted",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .updateWorkspaceSettings({ name: "x" })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
  });
});

describe("营业时间（CF-168）", () => {
  it("GET 解析 business_hours 读模型", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { ...makeWorkspace(), business_hours: BUSINESS_HOURS }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.getWorkspaceSettings();

    expect(response.business_hours).toEqual(BUSINESS_HOURS);
    expect(response.business_hours?.saturday).toBeNull();
  });

  it("PATCH 保存七天营业时间并携带 CSRF", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { ...makeWorkspace(), business_hours: BUSINESS_HOURS }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.updateWorkspaceSettings({
      business_hours: BUSINESS_HOURS,
    });

    const [url, init] = recordedCall(fetchImpl);
    expect(init.method).toBe("PATCH");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(JSON.parse(String(init.body))).toEqual({ business_hours: BUSINESS_HOURS });
    expect(response.business_hours?.monday).toEqual({ open: "09:00", close: "18:00" });
  });

  it("显式 null 清除营业时间", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, makeWorkspace()),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.updateWorkspaceSettings({ business_hours: null });

    expect(JSON.parse(String(recordedCall(fetchImpl)[1].body))).toEqual({
      business_hours: null,
    });
    expect(response.business_hours).toBeNull();
  });
});
