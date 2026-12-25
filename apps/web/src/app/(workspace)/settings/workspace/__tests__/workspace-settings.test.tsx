import {
  ApiError,
  type ApiClient,
  type BusinessHours,
  type WorkspaceSettings,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/components/i18n-provider";
import { LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

const mocks = vi.hoisted(() => ({
  permissions: ["workspace:read", "workspace:manage"] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { WorkspaceSettingsView } from "../workspace-settings";

const BUSINESS_HOURS: BusinessHours = {
  monday: { open: "09:00", close: "18:00" },
  tuesday: { open: "09:00", close: "18:00" },
  wednesday: { open: "09:00", close: "18:00" },
  thursday: { open: "09:00", close: "18:00" },
  friday: { open: "09:00", close: "18:00" },
  saturday: null,
  sunday: null,
};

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
    business_hours: null,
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
        business_hours:
          "business_hours" in request
            ? (request.business_hours ?? null)
            : null,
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
  it("Owner 看到可编辑表单并保存 name/timezone/营业时间", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WorkspaceSettingsView client={client} />);

    const nameInput = await screen.findByLabelText("工作区名称");
    expect(nameInput).toHaveValue("Pilot Workspace");
    expect(screen.getByLabelText("时区")).toHaveValue("UTC");
    expect(screen.getByText("pilot-workspace")).toBeInTheDocument();
    expect(screen.getByText("活跃")).toBeInTheDocument();
    // CF-209：语言代码显示为本地化可读标签。
    expect(screen.getByText("英语 (en)")).toBeInTheDocument();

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
        business_hours: {
          monday: { open: "09:00", close: "18:00" },
          tuesday: { open: "09:00", close: "18:00" },
          wednesday: { open: "09:00", close: "18:00" },
          thursday: { open: "09:00", close: "18:00" },
          friday: { open: "09:00", close: "18:00" },
          saturday: null,
          sunday: null,
        },
      }),
    );
    expect(await screen.findByText("工作区设置已保存。")).toBeInTheDocument();
  });

  it("营业时间编辑区渲染七天并保存修改", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      getWorkspaceSettings: vi.fn(async () =>
        makeWorkspace({ business_hours: BUSINESS_HOURS }),
      ),
    });
    render(<WorkspaceSettingsView client={client} />);

    const mondayOpen = await screen.findByLabelText("周一开始时间");
    expect(mondayOpen).toHaveValue("09:00");
    expect(screen.getByLabelText("周二结束时间")).toHaveValue("18:00");

    // 周六默认已保存为休息：勾选应可见且时间输入被禁用。
    const saturdayClosed = screen.getByRole("checkbox", {
      name: /周六/,
    }) as HTMLInputElement;
    expect(saturdayClosed).toBeChecked();
    expect(screen.getByLabelText("周六开始时间")).toBeDisabled();

    // 修改周一时间并保存。
    await user.type(mondayOpen, "8");
    // type="time" 输入 "8" 会填成 "08:xx"，直接用 change 事件设置完整值。
    const mondayOpenInput = screen.getByLabelText("周一开始时间");
    await user.clear(mondayOpenInput);
    await user.type(mondayOpenInput, "08:30");
    await user.click(screen.getByRole("button", { name: "保存设置" }));

    await waitFor(() => {
      const call = vi.mocked(client.updateWorkspaceSettings).mock.calls.at(-1)?.[0];
      expect(call?.business_hours?.monday).toEqual({ open: "08:30", close: "18:00" });
    });
  });

  it("休息日开关控制时间输入并发送 null", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WorkspaceSettingsView client={client} />);

    const fridayClosed = await screen.findByRole("checkbox", {
      name: /周五/,
    });
    await user.click(fridayClosed);
    expect(screen.getByLabelText("周五开始时间")).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "保存设置" }));

    await waitFor(() => {
      const call = vi.mocked(client.updateWorkspaceSettings).mock.calls.at(-1)?.[0];
      expect(call?.business_hours?.friday).toBeNull();
    });
  });

  it("全部休息也发送七天对象", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WorkspaceSettingsView client={client} />);

    // 默认草稿周一到周五工作、周六周日休息，只需勾选工作日。
    for (const day of ["周一", "周二", "周三", "周四", "周五"]) {
      await user.click(
        await screen.findByRole("checkbox", { name: new RegExp(day) }),
      );
    }
    await user.click(screen.getByRole("button", { name: "保存设置" }));

    await waitFor(() => {
      const call = vi.mocked(client.updateWorkspaceSettings).mock.calls.at(-1)?.[0];
      expect(call?.business_hours).toEqual({
        monday: null,
        tuesday: null,
        wednesday: null,
        thursday: null,
        friday: null,
        saturday: null,
        sunday: null,
      });
    });
  });

  it("清除营业时间发送 null", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      getWorkspaceSettings: vi.fn(async () =>
        makeWorkspace({ business_hours: BUSINESS_HOURS }),
      ),
    });
    render(<WorkspaceSettingsView client={client} />);

    await user.click(await screen.findByRole("button", { name: "清除营业时间" }));

    await waitFor(() =>
      expect(client.updateWorkspaceSettings).toHaveBeenCalledWith({
        business_hours: null,
      }),
    );
    expect(await screen.findByText("营业时间已清除。")).toBeInTheDocument();
  });

  it("未配置营业时间时表单使用默认工作日草稿", async () => {
    const client = makeClient();
    render(<WorkspaceSettingsView client={client} />);

    const mondayOpen = await screen.findByLabelText("周一开始时间");
    expect(mondayOpen).toHaveValue("09:00");
    expect(mondayOpen).toBeEnabled();
    expect(screen.getByLabelText("周六开始时间")).toBeDisabled();
    expect(screen.getByLabelText("周日开始时间")).toBeDisabled();
  });

  it("只读角色看不到表单，只读展示七天", async () => {
    mocks.permissions = ["workspace:read"];
    const client = makeClient({
      getWorkspaceSettings: vi.fn(async () =>
        makeWorkspace({ business_hours: BUSINESS_HOURS }),
      ),
    });
    render(<WorkspaceSettingsView client={client} />);

    expect(await screen.findByText("pilot-workspace")).toBeInTheDocument();
    expect(screen.queryByLabelText("工作区名称")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "保存设置" })).not.toBeInTheDocument();
    expect(screen.getAllByText("09:00 – 18:00")).toHaveLength(5);
    expect(screen.getAllByText("休息")).toHaveLength(2);
    expect(screen.getByText(/修改需要 Owner 权限/)).toBeInTheDocument();
  });

  it("只读角色在未配置时看到未配置提示", async () => {
    mocks.permissions = ["workspace:read"];
    render(<WorkspaceSettingsView client={makeClient()} />);

    expect(await screen.findByText("未配置营业时间。")).toBeInTheDocument();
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

describe("WorkspaceSettingsView 英文界面（CF-211）", () => {
  afterEach(() => {
    window.localStorage.clear();
  });

  it("营业时间星期标签在 English 下显示 Monday…Sunday，而不是中文", async () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, "en-US");
    render(
      <I18nProvider>
        <WorkspaceSettingsView client={makeClient()} />
      </I18nProvider>,
    );

    const fieldset = await screen.findByRole("group", { name: "Business hours" });
    for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]) {
      expect(within(fieldset).getByText(day)).toBeInTheDocument();
    }
    for (const day of ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]) {
      expect(within(fieldset).queryByText(day)).not.toBeInTheDocument();
    }
  });
});
