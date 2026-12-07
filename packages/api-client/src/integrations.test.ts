import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildContactCrmMappingsPath,
  buildCrmContactRecordByExternalIdPath,
  buildCrmContactRecordsPath,
  buildEmailConnectionRotatePath,
  buildEmailConnectionSendersPath,
  buildEmailConnectionTestPath,
  buildEmailConnectionsPath,
  buildEmailSenderVerifyPath,
  buildFieldMappingVersionPath,
  buildFieldMappingsPath,
  buildHighLevelCapabilitiesPath,
  buildHighLevelConnectionPath,
  buildHighLevelConnectionRevokePath,
  buildHighLevelConnectionRotatePath,
  buildHighLevelConnectionTestPath,
  buildHighLevelConnectionsPath,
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

describe("GoHighLevel 集成路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildHighLevelCapabilitiesPath()).toBe("/api/v1/integrations/highlevel/capabilities");
    expect(buildHighLevelConnectionsPath()).toBe("/api/v1/integrations/highlevel/connections");
    expect(buildHighLevelConnectionPath("conn-1")).toBe(
      "/api/v1/integrations/highlevel/connections/conn-1",
    );
    expect(buildHighLevelConnectionRotatePath("conn-1")).toBe(
      "/api/v1/integrations/highlevel/connections/conn-1/rotate",
    );
    expect(buildHighLevelConnectionRevokePath("conn-1")).toBe(
      "/api/v1/integrations/highlevel/connections/conn-1/revoke",
    );
    expect(buildHighLevelConnectionTestPath("conn-1")).toBe(
      "/api/v1/integrations/highlevel/connections/conn-1/test",
    );
  });

  it("对路径参数做百分号编码", () => {
    expect(buildHighLevelConnectionPath("a/b c")).toBe(
      "/api/v1/integrations/highlevel/connections/a%2Fb%20c",
    );
    expect(buildHighLevelConnectionTestPath("a/b c")).toBe(
      "/api/v1/integrations/highlevel/connections/a%2Fb%20c/test",
    );
  });
});

describe("邮件集成路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildEmailConnectionsPath()).toBe("/api/v1/integrations/email/connections");
    expect(buildEmailConnectionRotatePath("conn-2")).toBe(
      "/api/v1/integrations/email/connections/conn-2/rotate",
    );
    expect(buildEmailConnectionTestPath("conn-2")).toBe(
      "/api/v1/integrations/email/connections/conn-2/test",
    );
    expect(buildEmailConnectionSendersPath("conn-2")).toBe(
      "/api/v1/integrations/email/connections/conn-2/senders",
    );
    expect(buildEmailSenderVerifyPath("sender-1")).toBe(
      "/api/v1/integrations/email/senders/sender-1/verify",
    );
  });

  it("对路径参数做百分号编码", () => {
    expect(buildEmailConnectionSendersPath("a/b c")).toBe(
      "/api/v1/integrations/email/connections/a%2Fb%20c/senders",
    );
    expect(buildEmailSenderVerifyPath("a/b c")).toBe(
      "/api/v1/integrations/email/senders/a%2Fb%20c/verify",
    );
  });
});

describe("CRM 映射路径", () => {
  it("联系人映射与记录列表与后端路由逐字一致", () => {
    expect(buildContactCrmMappingsPath("contact-1")).toBe(
      "/api/v1/integrations/crm/contacts/contact-1/mappings",
    );
    expect(buildCrmContactRecordsPath()).toBe("/api/v1/integrations/crm/contact-records");
  });

  it("只编码 allowlist 参数且不含 tenant_id", () => {
    const path = buildContactCrmMappingsPath("contact-1", {
      provider: "highlevel",
      limit: 25,
      offset: 50,
    });
    const [pathname, query = ""] = path.split("?");
    const params = new URLSearchParams(query);

    expect(pathname).toBe("/api/v1/integrations/crm/contacts/contact-1/mappings");
    expect(params.get("provider")).toBe("highlevel");
    expect(params.get("limit")).toBe("25");
    expect(params.get("offset")).toBe("50");
    expect(params.has("tenant_id")).toBe(false);

    const listPath = buildCrmContactRecordsPath({ provider: "", offset: 0, limit: 10 });
    expect(listPath).toBe("/api/v1/integrations/crm/contact-records?limit=10");
  });

  it("按外部记录反查需要两个必填参数", () => {
    expect(
      buildCrmContactRecordByExternalIdPath({
        provider: "highlevel",
        external_contact_id: "ext/1",
      }),
    ).toBe(
      "/api/v1/integrations/crm/contact-records/by-external-id?provider=highlevel&external_contact_id=ext%2F1",
    );
    expect(() =>
      buildCrmContactRecordByExternalIdPath({ provider: "", external_contact_id: "ext-1" }),
    ).toThrow(TypeError);
    expect(() =>
      buildCrmContactRecordByExternalIdPath({ provider: "highlevel", external_contact_id: "" }),
    ).toThrow(TypeError);
  });

  it("字段映射路径与版本参数", () => {
    expect(buildFieldMappingsPath()).toBe("/api/v1/integrations/crm/field-mappings");
    expect(buildFieldMappingsPath({ version: "v2" })).toBe(
      "/api/v1/integrations/crm/field-mappings?version=v2",
    );
    expect(buildFieldMappingVersionPath("v2")).toBe("/api/v1/integrations/crm/field-mappings/v2");
    expect(buildFieldMappingVersionPath("a/b c")).toBe(
      "/api/v1/integrations/crm/field-mappings/a%2Fb%20c",
    );
  });
});

describe("ApiClient 集成方法", () => {
  const fakeToken = "fake-token-not-a-real-secret-0001";
  const fakeCredential = "fake-credential-not-a-real-secret-0001";

  it("读取方法使用 GET 且不带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { items: [] })) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.listHighLevelConnections();
    await client.getHighLevelCapabilities();
    await client.listEmailConnections();
    await client.getFieldMappings();
    await client.getFieldMappingVersion("v1");
    await client.listContactCrmMappings("contact-1");
    await client.listCrmContactRecords();
    await client.lookupCrmContactRecord({ provider: "highlevel", external_contact_id: "ext-1" });

    const urls = vi.mocked(fetchImpl).mock.calls.map(([url]) => String(url));
    expect(urls).toEqual([
      "/api/v1/integrations/highlevel/connections",
      "/api/v1/integrations/highlevel/capabilities",
      "/api/v1/integrations/email/connections",
      "/api/v1/integrations/crm/field-mappings",
      "/api/v1/integrations/crm/field-mappings/v1",
      "/api/v1/integrations/crm/contacts/contact-1/mappings",
      "/api/v1/integrations/crm/contact-records",
      "/api/v1/integrations/crm/contact-records/by-external-id?provider=highlevel&external_contact_id=ext-1",
    ]);
    for (const [, init] of vi.mocked(fetchImpl).mock.calls) {
      expect(init?.method).toBe("GET");
      expect(init?.credentials).toBe("include");
      expect(new Headers(init?.headers).get("X-CSRF-Token")).toBeNull();
    }
  });

  it("创建与轮换把一次性凭据放进 JSON 请求体并携带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(201, { id: "conn-1" })) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.createHighLevelConnection({ location_id: "loc-1", token: fakeToken });
    await client.rotateHighLevelConnection("conn-1", { token: fakeToken });
    await client.createEmailConnection({ provider: "sparkpost", credential: fakeCredential });
    await client.rotateEmailConnection("conn-2", { credential: fakeCredential });

    const [createUrl, createInit] = recordedCall(fetchImpl, 0);
    expect(createUrl).toBe("/api/v1/integrations/highlevel/connections");
    expect(createInit.method).toBe("POST");
    expect(new Headers(createInit.headers).get("X-CSRF-Token")).toBe("token");
    expect(new Headers(createInit.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(createInit.body))).toEqual({ location_id: "loc-1", token: fakeToken });

    const [rotateUrl, rotateInit] = recordedCall(fetchImpl, 1);
    expect(rotateUrl).toBe("/api/v1/integrations/highlevel/connections/conn-1/rotate");
    expect(JSON.parse(String(rotateInit.body))).toEqual({ token: fakeToken });

    const [emailCreateUrl, emailCreateInit] = recordedCall(fetchImpl, 2);
    expect(emailCreateUrl).toBe("/api/v1/integrations/email/connections");
    expect(JSON.parse(String(emailCreateInit.body))).toEqual({
      provider: "sparkpost",
      credential: fakeCredential,
    });

    const [emailRotateUrl, emailRotateInit] = recordedCall(fetchImpl, 3);
    expect(emailRotateUrl).toBe("/api/v1/integrations/email/connections/conn-2/rotate");
    expect(JSON.parse(String(emailRotateInit.body))).toEqual({ credential: fakeCredential });
  });

  it("撤销、测试、登记与验证发件人使用 POST 且不带请求体", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, {})) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token" });

    await client.revokeHighLevelConnection("conn-1");
    await client.testHighLevelConnection("conn-1");
    await client.testEmailConnection("conn-2");
    await client.registerEmailSender("conn-2", {
      from_address: "sender@example.test",
      domain: "example.test",
    });
    await client.verifyEmailSender("sender-1");

    expect(vi.mocked(fetchImpl).mock.calls.map(([url]) => String(url))).toEqual([
      "/api/v1/integrations/highlevel/connections/conn-1/revoke",
      "/api/v1/integrations/highlevel/connections/conn-1/test",
      "/api/v1/integrations/email/connections/conn-2/test",
      "/api/v1/integrations/email/connections/conn-2/senders",
      "/api/v1/integrations/email/senders/sender-1/verify",
    ]);
    const [, revokeInit] = recordedCall(fetchImpl, 0);
    const [, testInit] = recordedCall(fetchImpl, 1);
    const [, verifyInit] = recordedCall(fetchImpl, 4);
    expect(revokeInit.method).toBe("POST");
    expect(revokeInit.body).toBeUndefined();
    expect(new Headers(revokeInit.headers).get("X-CSRF-Token")).toBe("token");
    expect(testInit.body).toBeUndefined();
    expect(verifyInit.body).toBeUndefined();
    const [, senderInit] = recordedCall(fetchImpl, 3);
    expect(JSON.parse(String(senderInit.body))).toEqual({
      from_address: "sender@example.test",
      domain: "example.test",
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
      .createEmailConnection({ provider: "sparkpost", credential: fakeCredential })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(403);
    expect((error as ApiError).isForbidden).toBe(true);
    expect((error as ApiError).isUnauthorized).toBe(false);
    expect((error as ApiError).code).toBe("permission_denied");
  });
});
