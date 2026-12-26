import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("next=%2Freviews"),
}));

import { I18nProvider, useI18n } from "@/components/i18n-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { LoginPanel } from "@/components/login-panel";
import { LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

function StatefulField() {
  const { t } = useI18n();
  const [value, setValue] = useState("");
  return (
    <label>
      {t("common.workspaceLabel")}
      <input aria-label={t("common.workspaceFallback")} value={value} onChange={(event) => setValue(event.target.value)} />
    </label>
  );
}

describe("语言切换", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.className = "";
  });

  afterEach(() => {
    window.localStorage.clear();
  });

  it("顶栏切换到 English 后登录页文案即时变为英文", async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <LoginPanel />
      </I18nProvider>,
    );

    expect(screen.getByRole("heading", { name: "登录 ClientFlow 工作台" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "登录工作台" })).toBeInTheDocument();
    expect(screen.queryByText(/开发环境|环境说明|mock|OD-17/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "English" }));

    expect(
      screen.getByRole("heading", { name: "Sign in to the ClientFlow workspace" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in to workspace" })).toBeInTheDocument();
    expect(screen.queryByText(/Development|Environment notes|mock|OD-17/i)).toBeNull();
    expect(screen.getByRole("button", { name: "English" })).toHaveAttribute("aria-pressed", "true");
    expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe("en-US");
    expect(document.documentElement.lang).toBe("en-US");
  });

  it("切换语言不会丢失页面内的表单状态", async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <LanguageSwitcher />
        <StatefulField />
      </I18nProvider>,
    );

    const input = screen.getByRole("textbox", { name: "工作区" });
    await user.type(input, "Acme");
    await user.click(screen.getByRole("button", { name: "English" }));

    expect(screen.getByRole("textbox", { name: "Workspace" })).toHaveValue("Acme");
    expect(screen.getByText("Current workspace")).toBeInTheDocument();
  });

  it("初始化时读取 localStorage 中的英文选择", () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, "en-US");
    render(
      <I18nProvider>
        <LoginPanel />
      </I18nProvider>,
    );

    expect(
      screen.getByRole("heading", { name: "Sign in to the ClientFlow workspace" }),
    ).toBeInTheDocument();
  });
});
