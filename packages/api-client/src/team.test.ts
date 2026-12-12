import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildTeamInvitationsPath,
  buildTeamMemberPath,
  buildTeamPath,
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

function makeMember(overrides: Record<string, unknown> = {}) {
  return {
    membership_id: "membership-1",
    user_id: "user-1",
    email: "member@example.test",
    display_name: "测试成员",
    role: "operator",
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

describe("团队与角色路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildTeamPath()).toBe("/api/v1/settings/team");
    expect(buildTeamMemberPath("membership-1")).toBe(
      "/api/v1/settings/team/membership-1",
    );
    expect(buildTeamInvitationsPath()).toBe(
      "/api/v1/settings/team/invitations",
    );
  });
});

describe("团队与角色方法", () => {
  it("列出成员使用 GET，不携带 CSRF", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { items: [makeMember()] }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const response = await client.listTeamMembers();

    const [url, init] = recordedCall(fetchImpl, 0);
    expect(url).toBe("/api/v1/settings/team");
    expect(init.method ?? "GET").toBe("GET");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBeNull();
    expect(response.items).toHaveLength(1);
    expect(response.items[0]).toMatchObject({
      membership_id: "membership-1",
      role: "operator",
      status: "active",
    });
  });

  it("更新成员使用 PATCH、携带 CSRF 与请求体", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, makeMember({ role: "admin" })),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const updated = await client.updateTeamMember("membership-1", {
      role: "admin",
      status: "suspended",
    });

    const [url, init] = recordedCall(fetchImpl, 0);
    expect(url).toBe("/api/v1/settings/team/membership-1");
    expect(init.method).toBe("PATCH");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual({
      role: "admin",
      status: "suspended",
    });
    expect(updated.role).toBe("admin");
  });

  it("未知成员映射为可判定的 404 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(404, {
        status: "error",
        code: "membership_not_found",
        detail: "The membership does not exist in this workspace.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .updateTeamMember("missing", { role: "viewer" })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(404);
    expect((error as ApiError).code).toBe("membership_not_found");
  });

  it("业务冲突映射为可判定的 409 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(409, {
        status: "error",
        code: "last_owner",
        detail: "The last active owner cannot be suspended.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .updateTeamMember("membership-1", { status: "suspended" })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).code).toBe("last_owner");
  });

  it("邀请成员使用 POST、携带 CSRF 与请求体并返回 201", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(
        201,
        makeMember({
          membership_id: "membership-2",
          email: "invitee@example.test",
          role: "viewer",
          status: "invited",
        }),
      ),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const created = await client.inviteTeamMember({
      email: "invitee@example.test",
      display_name: "受邀成员",
      role: "viewer",
    });

    const [url, init] = recordedCall(fetchImpl, 0);
    expect(url).toBe("/api/v1/settings/team/invitations");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token");
    expect(JSON.parse(String(init.body))).toEqual({
      email: "invitee@example.test",
      display_name: "受邀成员",
      role: "viewer",
    });
    expect(created.status).toBe("invited");
    expect(created.email).toBe("invitee@example.test");
  });

  it("邀请冲突映射为可判定的 409 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(409, {
        status: "error",
        code: "invitation_exists",
        detail: "An invitation for this email is already pending.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    const error = await client
      .inviteTeamMember({ email: "invitee@example.test", role: "viewer" })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).code).toBe("invitation_exists");
  });
});
