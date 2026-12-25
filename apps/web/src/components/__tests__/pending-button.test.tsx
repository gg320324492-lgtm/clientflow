import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PendingButton } from "@/components/pending-button";

describe("PendingButton（CF-210）", () => {
  it("pending 时展示 spinner、禁用按钮并标记 aria-busy", () => {
    render(
      <PendingButton pending pendingLabel="保存中…">
        保存
      </PendingButton>,
    );

    const button = screen.getByRole("button", { name: "保存中…" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button.querySelector(".button-spinner")).not.toBeNull();
  });

  it("非 pending 时保持原样式与可点击", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <PendingButton variant="secondary" onClick={onClick}>
        刷新
      </PendingButton>,
    );

    const button = screen.getByRole("button", { name: "刷新" });
    expect(button).toHaveClass("button-secondary");
    expect(button).toBeEnabled();
    expect(button).not.toHaveAttribute("aria-busy");
    expect(button.querySelector(".button-spinner")).toBeNull();

    await user.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
  });
});
