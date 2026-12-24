import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ThemeProvider } from "@/components/theme-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { THEME_STORAGE_KEY } from "@/lib/theme/theme";

type Listener = (event: { matches: boolean }) => void;

function installMatchMedia(initialMatches: boolean) {
  let matches = initialMatches;
  const listeners = new Set<Listener>();
  const media = {
    get matches() {
      return matches;
    },
    media: "(prefers-color-scheme: dark)",
    onchange: null,
    addEventListener: (_event: string, listener: Listener) => listeners.add(listener),
    removeEventListener: (_event: string, listener: Listener) => listeners.delete(listener),
    addListener: (listener: Listener) => listeners.add(listener),
    removeListener: (listener: Listener) => listeners.delete(listener),
    dispatchEvent: vi.fn(),
  };
  window.matchMedia = vi.fn().mockImplementation(() => media);
  return {
    setSystemDark(next: boolean) {
      matches = next;
      listeners.forEach((listener) => listener({ matches }));
    },
  };
}

function renderToggle() {
  return render(
    <ThemeProvider>
      <ThemeToggle />
    </ThemeProvider>,
  );
}

describe("ThemeToggle", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
    document.documentElement.classList.remove("dark");
    installMatchMedia(false);
  });

  it("默认跟随系统，系统暗色时生效暗色", async () => {
    installMatchMedia(true);
    renderToggle();
    await waitFor(() => {
      expect(document.documentElement.dataset.theme).toBe("dark");
    });
    expect(screen.getByRole("button", { name: /当前：跟随系统/ })).toBeInTheDocument();
  });

  it("点击按亮色 → 暗色 → 跟随系统循环并即时改变 html 属性", async () => {
    const user = userEvent.setup();
    renderToggle();
    const button = screen.getByRole("button", { name: /切换主题/ });
    await waitFor(() => expect(button).toHaveAttribute("data-theme-preference", "system"));

    await user.click(button); // system → light
    expect(button).toHaveAttribute("data-theme-preference", "light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");

    await user.click(button); // light → dark
    expect(button).toHaveAttribute("data-theme-preference", "dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");

    await user.click(button); // dark → system
    expect(button).toHaveAttribute("data-theme-preference", "system");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("system");
  });

  it("刷新后从 localStorage 读取上次选择", async () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");
    renderToggle();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /当前：暗色/ })).toBeInTheDocument();
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("跟随系统时响应系统配色切换", async () => {
    const media = installMatchMedia(false);
    window.localStorage.setItem(THEME_STORAGE_KEY, "system");
    renderToggle();
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));

    media.setSystemDark(true);
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("dark"));

    media.setSystemDark(false);
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
  });
});
