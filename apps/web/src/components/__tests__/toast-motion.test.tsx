import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider, useToast } from "@/components/toast-provider";

function Trigger() {
  const { notify } = useToast();
  return (
    <button type="button" onClick={() => notify("保存成功", "success")}>
      触发提示
    </button>
  );
}

function renderToast() {
  return render(
    <ToastProvider>
      <Trigger />
    </ToastProvider>,
  );
}

describe("Toast 动效与计时（CF-210）", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("关闭后先进入离场态，动画结束再卸载", () => {
    vi.useFakeTimers();
    renderToast();
    fireEvent.click(screen.getByRole("button", { name: "触发提示" }));

    const toast = screen.getByRole("status");
    expect(toast).not.toHaveClass("toast-leaving");
    expect(toast.querySelector(".toast-progress")).not.toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "关闭提示" }));
    expect(toast).toHaveClass("toast-leaving");

    act(() => {
      vi.advanceTimersByTime(100);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("悬停暂停自动消失计时，移出后继续倒计时", () => {
    vi.useFakeTimers();
    renderToast();
    fireEvent.click(screen.getByRole("button", { name: "触发提示" }));

    const toast = screen.getByRole("status");
    act(() => {
      vi.advanceTimersByTime(1000);
    });

    fireEvent.mouseEnter(toast);
    act(() => {
      vi.advanceTimersByTime(10000);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();

    fireEvent.mouseLeave(toast);
    // 剩余约 2500ms + 180ms 离场动画。
    act(() => {
      vi.advanceTimersByTime(2600);
    });
    expect(screen.getByRole("status")).toHaveClass("toast-leaving");

    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
