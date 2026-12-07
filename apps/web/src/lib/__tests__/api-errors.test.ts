import { ApiError, NetworkError } from "@clientflow/api-client";
import { describe, expect, it } from "vitest";

import { presentApiError } from "@/lib/api-errors";

function unauthorized(): ApiError {
  return new ApiError(401, { code: "authentication_required", detail: "需要登录" }, "GET /auth/me");
}

function forbidden(): ApiError {
  return new ApiError(403, { code: "permission_denied", detail: "缺少权限" }, "GET /auth/tenant");
}

describe("presentApiError", () => {
  it("401 提示重新登录", () => {
    const presentation = presentApiError(unauthorized());

    expect(presentation.kind).toBe("unauthorized");
    expect(presentation.title).toBe("登录已过期");
    expect(presentation.action).toBe("sign-in");
  });

  it("403 提示角色权限不足，且与 401 明确不同", () => {
    const unauthorizedPresentation = presentApiError(unauthorized());
    const forbiddenPresentation = presentApiError(forbidden());

    expect(forbiddenPresentation.kind).toBe("forbidden");
    expect(forbiddenPresentation.title).toBe("没有访问权限");
    expect(forbiddenPresentation.action).toBe("contact-admin");
    expect(forbiddenPresentation.title).not.toBe(unauthorizedPresentation.title);
    expect(forbiddenPresentation.message).not.toBe(unauthorizedPresentation.message);
  });

  it("网络失败提示检查后端服务", () => {
    const presentation = presentApiError(new NetworkError());

    expect(presentation.kind).toBe("network");
    expect(presentation.action).toBe("retry");
  });
});
