import {
  ApiError,
  type ApiClient,
  type WorkspaceSettings,
} from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  permissions: ["workspace:read", "workspace:manage"] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { WorkspaceSettingsView } from "../workspace-settings";

function makeWorkspace(
  overrides: Partial<WorkspaceSettings> = {},
): WorkspaceSettings {
  return {
    id: "tenant-1",
    name: "Pilot Workspace",
    slug: "pilot-workspace",
    timezone: "UTC",
    locale: "en",
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function makeClient(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    getWorkspaceSettings: vi.fn(async () => makeWorkspace()),
    updateWorkspaceSettings: vi.fn(async (request) =>
      makeWorkspace({
        name: request.name ?? "Pilot Workspace",
        timezone: request.timezone ?? "UTC",
      }),
    ),
    logout: vi.fn(),
    ...overrides,
  } as unknown as ApiClient;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.permissions = ["workspace:read", "workspace:manage"];
});

describe("WorkspaceSettingsView", () => {
  it("Owner 看到可编辑表单并保存 name/timezone", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WorkspaceSettingsView client={client} />);

    const nameInput = await screen.findByLabelText("工作区名称");
    expect(nameInput).toHaveValue("Pilot Workspace");
    expect(screen.getByLabelText("时区")).toHaveValue("UTC");
    expect(screen.getByText("pilot-workspace")).toBeInTheDocument();
    expect(screen.getByText("活跃")).toBeInTheDocument();

    await user.clear(nameInput);
    await user.type(nameInput, "Renamed Workspace");
    const timezoneInput = screen.getByLabelText("时区");
    await user.clear(timezoneInput);
    await user.type(timezoneInput, "Asia/Shanghai");
    await user.click(screen.getByRole("button", { name: "保存设置" }));

    await waitFor(() =>
      expect(client.updateWorkspaceSettings).toHaveBeenCalledWith({
        name: "Renamed Workspace",
        timezone: "Asia/Shanghai",
      }),
    );
    expect(await screen.findByText("工作区设置已保存。")).toBeInTheDocument();
  });

  it("只读角色看不到表单", async () => {
    mocks.permissions = ["workspace:read"];
    render(<WorkspaceSettingsView client={makeClient()} />);

    expect(await screen.findByText("pilot-workspace")).toBeInTheDocument();
    expect(screen.queryByLabelText("工作区名称")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存设置" })).not.toBeInTheDocument();
    expect(screen.getByText(/修改需要 Owner 权限/)).toBeInTheDocument();
  });

  it("422 渲染校验错误", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      updateWorkspaceSettings: vi.fn(async () => {
        throw new ApiError(
          422,
          {
            title: "Unprocessable Entity",
            status: 422,
            detail: "timezone must be 'UTC' or an IANA Area/City name.",
            code: "validation_error",
          },
          "PATCH /api/v1/settings/workspace",
        );
      }),
    });
    render(<WorkspaceSettingsView client={client} />);

    const timezoneInput = await screen.findByLabelText("时区");
    await user.clear(timezoneInput);
    await user.type(timezoneInput, "not a zone");
    await user.click(screen.getByRole("button", { name: "保存设置" }));

    expect(await screen.findByText("提交内容未通过校验")).toBeInTheDocument();
  });
});
