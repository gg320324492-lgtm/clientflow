import { describe, expect, it, vi } from "vitest";

import { ApiError, NetworkError, createApiClient, readCookie } from "./index";

function jsonResponse(status: number, body: unknown, contentType = "application/json"): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": contentType },
  });
}

describe("readCookie", () => {
  it("读取并解码指定 cookie", () => {
    expect(readCookie("a=1; cf_csrf=tok%2Ben", "cf_csrf")).toBe("tok+en");
  });

  it("没有匹配项时返回 null", () => {
    expect(readCookie("a=1", "cf_csrf")).toBeNull();
    expect(readCookie("", "cf_csrf")).toBeNull();
  });
});

describe("createApiClient", () => {
  it("GET 请求带 credentials 且不带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        user: { id: "u1", email: "dev@example.test", display_name: "开发用户" },
        session: { expires_at: "2026-01-01T00:00:00Z", idle_expires_at: "2026-01-01T00:00:00Z" },
      }),
    ) as unknown as typeof fetch;

    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=abc" });
    const me = await client.getSession();

    expect(me.user.email).toBe("dev@example.test");
    const [, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(init?.credentials).toBe("include");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBeNull();
  });

  it("变更请求携带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () => new Response(null, { status: 204 })) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=secret" });

    await client.logout();

    const [url, init] = vi.mocked(fetchImpl).mock.calls[0]!;
    expect(url).toBe("/auth/logout");
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe("secret");
  });

  it("401 抛出带 problem-details 的 ApiError", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(
        401,
        { code: "authentication_required", detail: "请先登录" },
        "application/problem+json",
      ),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.getSession()).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      code: "authentication_required",
    });
    await expect(client.getSession()).rejects.toBeInstanceOf(ApiError);
  });

  it("网络失败包装为 NetworkError", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await expect(client.getSession()).rejects.toBeInstanceOf(NetworkError);
  });
});
