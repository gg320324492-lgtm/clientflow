import { ApiError, NetworkError, type ApiClient, type MeResponse } from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ replace: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/leads",
}));

import { AuthGuard } from "@/components/auth-guard";
import { SessionProvider } from "@/components/session-provider";

const ME: MeResponse = {
  user: { id: "user-1", email: "dev@example.test", display_name: "开发用户" },
  session: {
    expires_at: "2026-12-07T12:00:00Z",
    idle_expires_at: "2026-12-07T12:00:00Z",
  },
};

const TENANT = {
  tenant_id: "tenant-1",
  slug: "demo",
  name: "演示工作区",
  membership_id: "membership-1",
  role: "viewer" as const,
  user_id: "user-1",
};

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

function renderGuard(client: ApiClient) {
  return render(
    <SessionProvider client={client}>
      <AuthGuard>
        <p>受保护内容</p>
      </AuthGuard>
    </SessionProvider>,
  );
}

describe("AuthGuard", () => {
  beforeEach(() => {
    mocks.replace.mockReset();
  });

  it("已登录时渲染受保护内容", async () => {
    const client = makeClient({
      getSession: vi.fn().mockResolvedValue(ME),
      getTenantContext: vi.fn().mockResolvedValue(TENANT),
      getPermissions: vi.fn().mockResolvedValue({ role: "viewer", permissions: ["lead:read"] }),
    });

    renderGuard(client);

    expect(await screen.findByText("受保护内容")).toBeInTheDocument();
    expect(mocks.replace).not.toHaveBeenCalled();
  });

  it("未登录时跳转登录页并携带原目标", async () => {
    const client = makeClient({
      getSession: vi
        .fn()
        .mockRejectedValue(
          new ApiError(401, { code: "authentication_required" }, "GET /auth/me"),
        ),
    });

    renderGuard(client);

    await waitFor(() => {
      expect(mocks.replace).toHaveBeenCalledWith("/login?next=%2Fleads");
    });
    expect(screen.queryByText("受保护内容")).not.toBeInTheDocument();
  });

  it("403 时显示无权限提示而不是跳转登录页", async () => {
    const client = makeClient({
      getSession: vi.fn().mockResolvedValue(ME),
      getTenantContext: vi
        .fn()
        .mockRejectedValue(
          new ApiError(403, { code: "permission_denied" }, "GET /auth/tenant"),
        ),
      getPermissions: vi.fn().mockResolvedValue({ role: "viewer", permissions: [] }),
    });

    renderGuard(client);

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(mocks.replace).not.toHaveBeenCalled();
    expect(screen.queryByText("受保护内容")).not.toBeInTheDocument();
  });

  it("网络失败时显示可重试的错误态", async () => {
    const getSession = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValue(ME);
    const client = makeClient({
      getSession,
      getTenantContext: vi.fn().mockResolvedValue(TENANT),
      getPermissions: vi.fn().mockResolvedValue({ role: "viewer", permissions: ["lead:read"] }),
    });

    renderGuard(client);

    expect(await screen.findByText("无法连接服务")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "重试" }));
    expect(await screen.findByText("受保护内容")).toBeInTheDocument();
  });
});
