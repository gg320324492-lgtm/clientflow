import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildFollowUpPolicyPath,
  createApiClient,
  type CreateFollowUpPolicyRequest,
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

function makePolicy() {
  return {
    policy_version: "v-active",
    description: "Policy v-active",
    rules_hash: "a".repeat(64),
    effective_from: "2026-12-01T00:00:00Z",
    rules: [
      {
        rule_id: "eu-marketing-email",
        jurisdiction: "EU",
        channel: "email",
        message_purpose: "marketing",
        allowed: true,
        allowed_start_local_time: "09:00:00",
        allowed_end_local_time: "18:00:00",
        timezone_name: "Europe/Berlin",
        local_utc_offset_minutes: 60,
        frequency_limit_per_window: 3,
        frequency_window_hours: 168,
        basis_note: "Pilot policy basis.",
      },
    ],
  };
}

describe("跟进策略路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildFollowUpPolicyPath()).toBe("/api/v1/settings/follow-up");
  });
});

describe("getFollowUpPolicy", () => {
  it("GET 不携带 CSRF 并解析生效版本与规则", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, makePolicy()),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.getFollowUpPolicy();

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/follow-up");
    expect(init.method ?? "GET").toBe("GET");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBeNull();
    expect(response.policy_version).toBe("v-active");
    expect(response.rules).toHaveLength(1);
    expect(response.rules[0]).toMatchObject({
      rule_id: "eu-marketing-email",
      channel: "email",
      message_purpose: "marketing",
      allowed_start_local_time: "09:00:00",
    });
  });

  it("无生效版本时保留 null 与空规则", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        policy_version: null,
        description: null,
        rules_hash: null,
        effective_from: null,
        rules: [],
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "" });

    const response = await client.getFollowUpPolicy();

    expect(response.policy_version).toBeNull();
    expect(response.rules).toEqual([]);
  });

  it("权限错误映射为可判定的 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        status: "error",
        code: "permission_denied",
        detail: "settings:read is required",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "" });

    const error = await client.getFollowUpPolicy().catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(403);
    expect((error as ApiError).code).toBe("permission_denied");
  });
});

describe("createFollowUpPolicy", () => {
  const REQUEST: CreateFollowUpPolicyRequest = {
    policy_version: "v2026-12-13",
    description: "EU pilot policy",
    effective_from: "2026-12-13T00:00:00Z",
    rules: [
      {
        rule_id: "eu-marketing-email",
        jurisdiction: "EU",
        channel: "email",
        message_purpose: "marketing",
        allowed: true,
        allowed_start_local_time: "09:00:00",
        allowed_end_local_time: "18:00:00",
        timezone_name: "Europe/Berlin",
        local_utc_offset_minutes: 60,
        frequency_limit_per_window: 3,
        frequency_window_hours: 168,
        basis_note: "Pilot policy basis.",
      },
    ],
  };

  it("PUT 携带 CSRF 并按 201 解析读模型", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(201, makePolicy()),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.createFollowUpPolicy(REQUEST);

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/settings/follow-up");
    expect(init.method ?? "PUT").toBe("PUT");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(JSON.parse(String(init.body))).toEqual(REQUEST);
    expect(response.policy_version).toBe("v-active");
  });

  it("重复版本映射为 409 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(409, {
        status: "error",
        code: "policy_version_exists",
        detail: "This policy version already exists.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "" });

    const error = await client
      .createFollowUpPolicy(REQUEST)
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).code).toBe("policy_version_exists");
  });

  it("重复作用域映射为 409 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(409, {
        status: "error",
        code: "duplicate_rule_scope",
        detail: "Two rules share the same scope.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "" });

    const error = await client
      .createFollowUpPolicy(REQUEST)
      .catch((cause: unknown) => cause);

    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).code).toBe("duplicate_rule_scope");
  });

  it("校验失败映射为 422 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(422, {
        status: "error",
        code: "validation_error",
        detail: "Empty rules are not allowed.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "" });

    const error = await client
      .createFollowUpPolicy(REQUEST)
      .catch((cause: unknown) => cause);

    expect((error as ApiError).status).toBe(422);
  });
});
