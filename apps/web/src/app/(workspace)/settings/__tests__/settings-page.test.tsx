import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../integrations-settings", () => ({
  IntegrationsSettings: () => null,
}));

import SettingsPage from "../page";

describe("SettingsPage", () => {
  it("包含资格规则入口链接", () => {
    render(<SettingsPage />);

    const link = screen.getByRole("link", { name: /资格规则/ });
    expect(link).toHaveAttribute("href", "/settings/qualification");
  });
});
