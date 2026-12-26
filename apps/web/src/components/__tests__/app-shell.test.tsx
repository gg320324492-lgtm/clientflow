import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/activity/runs",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({
    user: { id: "u-1", email: "ops@example.com" },
    tenant: { id: "t-1", name: "示例工作区", role: "owner" },
    permissions: ["activity:read"],
    logout: vi.fn(),
  }),
}));

import { AppShell } from "@/components/app-shell";

describe("AppShell 布局骨架", () => {
  it("渲染顶栏、侧边导航与主区", () => {
    render(
      <AppShell>
        <section className="page">页面内容</section>
      </AppShell>,
    );

    const shell = document.querySelector(".app-shell");
    expect(shell).not.toBeNull();

    const header = screen.getByRole("banner");
    expect(header).toHaveClass("app-header");

    const body = shell?.querySelector(".app-body");
    expect(body).not.toBeNull();

    const nav = screen.getByRole("navigation", { name: "主导航" });
    expect(nav).toHaveClass("app-nav");
    expect(body?.contains(nav)).toBe(true);

    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main");
    expect(main).toHaveClass("app-main");
    expect(body?.contains(main)).toBe(true);
    expect(within(main).getByText("页面内容")).toBeInTheDocument();
  });

  it("顶栏铃铛与帮助气泡向下弹出，避免超出视口顶部（CF-215）", () => {
    render(<AppShell>内容</AppShell>);
    const header = screen.getByRole("banner");
    const tooltips = header.querySelectorAll(".ui-tooltip");
    expect(tooltips.length).toBeGreaterThanOrEqual(2);
    tooltips.forEach((node) => {
      expect(node).toHaveClass("ui-tooltip-bottom");
    });
  });

  it("顶栏展示账号邮箱并保留退出入口", () => {
    render(<AppShell>内容</AppShell>);

    expect(screen.getByText("ops@example.com")).toHaveClass("account-email");
    expect(screen.getByRole("button", { name: "退出登录" })).toBeInTheDocument();
  });

  it("品牌区不再展示开发环境徽标（CF-219）", () => {
    const { container } = render(<AppShell>内容</AppShell>);

    expect(container.querySelector(".env-badge")).toBeNull();
    expect(screen.queryByText("开发环境")).toBeNull();
  });
});
