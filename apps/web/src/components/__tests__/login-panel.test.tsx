import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("next=%2Freviews"),
}));

import { LoginPanel } from "@/components/login-panel";

describe("LoginPanel", () => {
  it("以企业级正式文案呈现标题、能力要点与登录入口", () => {
    render(<LoginPanel />);

    expect(screen.getByRole("heading", { name: "登录 ClientFlow 工作台" })).toBeInTheDocument();
    expect(screen.getByText("使用当前工作区的身份提供方继续。")).toBeInTheDocument();
    expect(screen.getByText("CRM 之上的 AI 线索运营层")).toBeInTheDocument();
    expect(screen.getByText("线索入站与资格判定")).toBeInTheDocument();
    expect(screen.getByText("人工复核与通信许可")).toBeInTheDocument();
    expect(screen.getByText("全程可追踪、可恢复、可擦除")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "登录工作台" })).toBeInTheDocument();
  });

  it("不再呈现开发环境徽标、环境说明或可折叠技术细节（CF-219）", () => {
    const { container } = render(<LoginPanel />);

    expect(container.querySelector(".env-badge")).toBeNull();
    expect(container.querySelector(".login-env-notes")).toBeNull();
    expect(container.querySelector("details")).toBeNull();
    expect(container.querySelector(".login-brand-env")).toBeNull();
    expect(container.querySelector(".login-brand")).toBeNull();
    expect(screen.queryByText(/开发环境|开发模式|环境说明|mock|OD-17|本地开发/)).toBeNull();
    expect(screen.getByText("© 2026 ClientFlow · 企业版工作台")).toBeInTheDocument();
  });

  it("显示登录后要回到的目标路径", () => {
    render(<LoginPanel />);

    expect(screen.getByText("/reviews")).toBeInTheDocument();
  });
});
