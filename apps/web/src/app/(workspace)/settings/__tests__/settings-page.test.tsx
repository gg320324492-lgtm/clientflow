import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  search: "",
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace, push: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(mocks.search),
}));

vi.mock("../integrations-settings", () => ({
  IntegrationsSettings: () => "integrations-panel",
}));

vi.mock("../team/team-settings", () => ({
  TeamSettings: () => "team-panel",
}));

vi.mock("../follow-up/follow-up-settings", () => ({
  FollowUpSettings: () => "follow-up-panel",
}));

vi.mock("../qualification/qualification-settings", () => ({
  QualificationSettings: () => "qualification-panel",
}));

vi.mock("../workspace/workspace-settings-container", () => ({
  WorkspaceSettingsContainer: () => "workspace-panel",
}));

import { I18nProvider } from "@/components/i18n-provider";
import { LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

import SettingsPage from "../page";

describe("SettingsPage 标签页", () => {
  beforeEach(() => {
    mocks.search = "";
    mocks.replace.mockReset();
    window.localStorage.clear();
  });

  afterEach(() => {
    window.localStorage.clear();
  });

  it("默认激活集成与连接标签并渲染集成内容，不再显示旧导航卡片", () => {
    render(<SettingsPage />);

    const activeTab = screen.getByRole("tab", { name: "集成与连接" });
    expect(activeTab).toHaveAttribute("aria-selected", "true");
    expect(activeTab).toHaveAttribute("aria-controls", "settings-panel-integrations");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("integrations-panel");
    expect(screen.queryByRole("link", { name: /团队与角色/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /资格规则/ })).not.toBeInTheDocument();
  });

  it("点击标签在当前页切换内容并同步 ?tab= 到 URL", async () => {
    const user = userEvent.setup();
    render(<SettingsPage />);

    await user.click(screen.getByRole("tab", { name: "团队与角色" }));

    expect(screen.getByRole("tab", { name: "团队与角色" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: "集成与连接" })).toHaveAttribute(
      "aria-selected",
      "false",
    );
    expect(screen.getByRole("tabpanel")).toHaveTextContent("team-panel");
    expect(mocks.replace).toHaveBeenCalledWith("/settings?tab=team", { scroll: false });

    await user.click(screen.getByRole("tab", { name: "跟进策略" }));
    expect(screen.getByRole("tabpanel")).toHaveTextContent("follow-up-panel");

    await user.click(screen.getByRole("tab", { name: "资格规则" }));
    expect(screen.getByRole("tabpanel")).toHaveTextContent("qualification-panel");

    await user.click(screen.getByRole("tab", { name: "工作区设置" }));
    expect(screen.getByRole("tabpanel")).toHaveTextContent("workspace-panel");
    expect(mocks.replace).toHaveBeenLastCalledWith("/settings?tab=workspace", {
      scroll: false,
    });
  });

  it("切换标签时复用同一面板节点，避免重挂载引起的滚动位置跳动", async () => {
    const user = userEvent.setup();
    render(<SettingsPage />);

    const initialPanel = screen.getByRole("tabpanel");
    await user.click(screen.getByRole("tab", { name: "团队与角色" }));

    expect(screen.getByRole("tabpanel")).toBe(initialPanel);
    expect(initialPanel).toHaveTextContent("team-panel");
  });

  it("通过查询参数直接激活对应标签，并保留其他查询参数", () => {
    mocks.search = "tab=qualification&source=bookmark";
    render(<SettingsPage />);

    expect(screen.getByRole("tab", { name: "资格规则" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: "集成与连接" })).toHaveAttribute(
      "aria-selected",
      "false",
    );
    const panel = screen.getByRole("tabpanel");
    expect(panel).toHaveTextContent("qualification-panel");
    expect(panel).toHaveAttribute("aria-labelledby", "settings-tab-qualification");
  });

  it("未知标签回退到默认标签", () => {
    mocks.search = "tab=unknown";
    render(<SettingsPage />);

    expect(screen.getByRole("tab", { name: "集成与连接" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tabpanel")).toHaveTextContent("integrations-panel");
  });

  it("支持左右方向键与 Home/End 切换标签并移动焦点", async () => {
    const user = userEvent.setup();
    render(<SettingsPage />);

    const integrations = screen.getByRole("tab", { name: "集成与连接" });
    const team = screen.getByRole("tab", { name: "团队与角色" });
    const workspace = screen.getByRole("tab", { name: "工作区设置" });

    integrations.focus();
    await user.keyboard("{ArrowRight}");
    expect(team).toHaveFocus();
    expect(team).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("team-panel");

    await user.keyboard("{End}");
    expect(workspace).toHaveFocus();
    expect(workspace).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("workspace-panel");

    await user.keyboard("{ArrowRight}");
    expect(integrations).toHaveFocus();
    expect(integrations).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{ArrowLeft}");
    expect(workspace).toHaveFocus();

    await user.keyboard("{Home}");
    expect(integrations).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("integrations-panel");
  });

  it("英文界面下标签与说明使用英文文案", () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, "en-US");
    render(
      <I18nProvider>
        <SettingsPage />
      </I18nProvider>,
    );

    expect(screen.getByRole("tab", { name: "Integrations & connections" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", { name: "Team & roles" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Follow-up policies" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Qualification rules" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Workspace settings" })).toBeInTheDocument();
  });
});
