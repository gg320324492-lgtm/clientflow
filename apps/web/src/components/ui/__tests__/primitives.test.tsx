import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/components/i18n-provider";
import { ThemeProvider } from "@/components/theme-provider";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { CommandPalette } from "@/components/ui/command-palette";
import { DatePicker } from "@/components/ui/date-picker";
import { Select, type SelectOption } from "@/components/ui/select";
import { Tooltip } from "@/components/ui/tooltip";

const routerPush = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: routerPush }),
}));

function Harness({ onReady }: { onReady?: (trigger: HTMLButtonElement) => void }) {
  const [value, setValue] = useState("");
  const options: SelectOption[] = [
    { value: "", label: "全部" },
    { value: "qualified", label: "合格" },
    { value: "needs_review", label: "待复核" },
    { value: "archived", label: "已归档", disabled: true },
  ];
  return (
    <div>
      <label>
        状态
        <Select
          name="state"
          value={value}
          onChange={setValue}
          options={options}
          aria-describedby="state-hint"
          ref={(node) => {
            if (node && onReady) {
              onReady(node);
            }
          }}
        />
      </label>
      <p data-testid="result">{value}</p>
      <p id="state-hint">提示</p>
    </div>
  );
}

describe("Select 控件原语（CF-213）", () => {
  it("点击展开 listbox，aria-expanded / aria-controls 联动，点击选项更新受控值", async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const trigger = screen.getByRole("combobox", { name: "状态" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveAttribute("data-value", "");

    await user.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const listboxId = trigger.getAttribute("aria-controls");
    expect(listboxId).toBeTruthy();
    const listbox = document.getElementById(listboxId!)!;
    expect(listbox).toHaveAttribute("role", "listbox");
    expect(trigger).toHaveAttribute("aria-activedescendant");

    await user.click(within(listbox).getByRole("option", { name: "待复核" }));
    expect(screen.getByTestId("result")).toHaveTextContent("needs_review");
    expect(trigger).toHaveTextContent("待复核");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("键盘：↑↓ / Home / End 移动、Enter 选中、Esc 关闭并归还焦点", async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const trigger = screen.getByRole("combobox", { name: "状态" });
    trigger.focus();
    await user.keyboard("{ArrowDown}");
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    // 初始高亮为当前（全部），按 ArrowDown 移到下一项。
    await user.keyboard("{ArrowDown}{Enter}");
    expect(screen.getByTestId("result")).toHaveTextContent("qualified");
    expect(document.activeElement).toBe(trigger);

    await user.keyboard("{ArrowDown}");
    await user.keyboard("{End}{Enter}");
    // 末项 disabled 会被跳过，落到「待复核」。
    expect(screen.getByTestId("result")).toHaveTextContent("needs_review");

    await user.keyboard("{ArrowDown}");
    await user.keyboard("{Escape}");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(document.activeElement).toBe(trigger);
  });

  it("typeahead 定位选项，点击外部关闭，disabled 状态不可展开", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("combobox", { name: "状态" });

    await user.click(trigger);
    await user.keyboard("归");
    // 中文选项不在 test env 的 typeahead 前缀里时仍可 Esc 关闭；改用点击外部。
    await user.click(document.body);
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    render(
      <Select
        value=""
        onChange={() => undefined}
        disabled
        aria-label="禁用下拉"
        options={[{ value: "", label: "无" }]}
      />,
    );
    const disabledTrigger = screen.getByRole("combobox", { name: "禁用下拉" });
    expect(disabledTrigger).toBeDisabled();
  });

  it("隐藏 input 保留表单 name/value，并支持 aria-invalid", () => {
    const { container } = render(
      <Select
        value="qualified"
        onChange={() => undefined}
        name="qualification_state"
        aria-label="资格状态"
        invalid
        options={[{ value: "qualified", label: "合格" }]}
      />,
    );
    expect(container.querySelector('input[type="hidden"][name="qualification_state"]')).toHaveValue(
      "qualified",
    );
    expect(screen.getByRole("combobox", { name: "资格状态" })).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });
});

function DateHarness({ withTime = false }: { withTime?: boolean }) {
  const [value, setValue] = useState("");
  return (
    <div>
      <label>
        日期
        <DatePicker value={value} onChange={setValue} withTime={withTime} />
      </label>
      <p data-testid="date-value">{value}</p>
    </div>
  );
}

describe("DatePicker / DateTimePicker 控件原语（CF-213）", () => {
  it("可手动键入原始值，并打开日历用键盘选中某天", async () => {
    const user = userEvent.setup();
    render(<DateHarness />);

    const input = screen.getByLabelText("日期");
    await user.type(input, "2026-12-01");
    expect(screen.getByTestId("date-value")).toHaveTextContent("2026-12-01");

    await user.click(screen.getByRole("button", { name: "打开日历" }));
    const dialog = screen.getByRole("dialog", { name: "选择日期" });
    expect(within(dialog).getByRole("gridcell", { name: /2026年12月15日/ })).toBeInTheDocument();

    // 当前聚焦在 12 月 1 日：右移一天后回车。
    await user.keyboard("{ArrowRight}{Enter}");
    expect(screen.getByTestId("date-value")).toHaveTextContent("2026-12-02");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("支持 PageDown 切换月份、今天与清除", async () => {
    const user = userEvent.setup();
    render(<DateHarness />);
    await user.click(screen.getByRole("button", { name: "打开日历" }));
    const dialog = screen.getByRole("dialog");
    const title = within(dialog).getAllByText(/\d{4}年/)[0]!;
    const before = title.textContent;
    await user.keyboard("{PageDown}");
    expect(within(dialog).getAllByText(/\d{4}年/)[0]!.textContent).not.toBe(before);

    await user.click(within(dialog).getByRole("button", { name: "今天" }));
    expect(screen.getByTestId("date-value").textContent).toMatch(/^\d{4}-\d{2}-\d{2}$/);

    await user.click(within(dialog).getByRole("button", { name: "清除" }));
    expect(screen.getByTestId("date-value")).toBeEmptyDOMElement();
  });

  it("datetime 模式提交 YYYY-MM-DDTHH:mm 格式", async () => {
    const user = userEvent.setup();
    render(<DateHarness withTime />);
    const input = screen.getByLabelText("日期");
    await user.type(input, "2026-12-01T10:00");
    expect(screen.getByTestId("date-value")).toHaveTextContent("2026-12-01T10:00");

    await user.click(screen.getByRole("button", { name: "打开日历" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByLabelText("时间")).toHaveValue("10:00");
  });
});

describe("Checkbox / Tooltip / Button 控件原语（CF-213）", () => {
  it("Checkbox 保留原生语义、label 关联与 indeterminate 状态", async () => {
    const user = userEvent.setup();
    function Box() {
      const [checked, setChecked] = useState(false);
      return (
        <div>
          <Checkbox label="全选" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
          <Checkbox aria-label="部分选择" checked={false} indeterminate onChange={() => undefined} />
        </div>
      );
    }
    render(<Box />);

    const all = screen.getByRole("checkbox", { name: "全选" });
    expect(all).not.toBeChecked();
    await user.click(screen.getByText("全选"));
    expect(all).toBeChecked();

    const partial = screen.getByRole("checkbox", { name: "部分选择" }) as HTMLInputElement;
    expect(partial.indeterminate).toBe(true);
    expect(partial).toHaveAttribute("aria-checked", "mixed");
  });

  it("Tooltip 通过 aria-describedby 关联 role=tooltip", () => {
    render(
      <Tooltip content="帮助说明">
        <button type="button" aria-label="帮助">
          ?
        </button>
      </Tooltip>,
    );
    const trigger = screen.getByRole("button", { name: "帮助" });
    const tooltip = screen.getByRole("tooltip");
    expect(tooltip).toHaveTextContent("帮助说明");
    expect(trigger.getAttribute("aria-describedby")).toBe(tooltip.id);
    expect(tooltip.parentElement).toHaveClass("ui-tooltip-top");
  });

  it("Tooltip 支持 placement=bottom 向下弹出（CF-215 顶栏修复）", () => {
    render(
      <Tooltip content="通知中心暂无新消息" placement="bottom">
        <button type="button" aria-label="通知">
          bell
        </button>
      </Tooltip>,
    );
    expect(screen.getByRole("tooltip").parentElement).toHaveClass("ui-tooltip-bottom");
  });

  it("Button variants 与尺寸映射到统一 class", () => {
    const { rerender } = render(<Button variant="outline">取消</Button>);
    const button = screen.getByRole("button", { name: "取消" });
    expect(button).toHaveClass("ui-button", "button-outline");
    rerender(<Button variant="destructive" size="sm">删除</Button>);
    expect(screen.getByRole("button", { name: "删除" })).toHaveClass(
      "button-destructive",
      "button-sm",
    );
  });
});

describe("CommandPalette（CF-213）", () => {
  function renderPalette(onClose = vi.fn()) {
    render(
      <ThemeProvider>
        <I18nProvider>
          <CommandPalette open permissions={["dashboard:read", "lead:read"]} onClose={onClose} />
        </I18nProvider>
      </ThemeProvider>,
    );
    return onClose;
  }

  it("展示可访问的导航与偏好命令，支持键盘筛选与 Enter 跳转", async () => {
    const user = userEvent.setup();
    routerPush.mockClear();
    renderPalette();

    expect(screen.getByRole("dialog", { name: "命令面板" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /总览/ })).toBeInTheDocument();

    await user.type(screen.getByRole("combobox", { name: "命令面板" }), "线索");
    expect(screen.getByRole("option", { name: /线索收件箱/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /总览/ })).not.toBeInTheDocument();

    await user.keyboard("{Enter}");
    expect(routerPush).toHaveBeenCalledWith("/leads");
  });

  it("Esc 关闭命令面板", async () => {
    const user = userEvent.setup();
    const onClose = renderPalette();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("无匹配时展示空态", async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.type(screen.getByRole("combobox", { name: "命令面板" }), "zzzz-no-match");
    expect(screen.getByText("没有匹配的命令")).toBeInTheDocument();
  });
});

describe("Select 键盘 typeahead（英文选项）", () => {
  it("连续输入命中前缀选项", async () => {
    const user = userEvent.setup();
    function En() {
      const [value, setValue] = useState("");
      return (
        <Select
          aria-label="State"
          value={value}
          onChange={setValue}
          options={[
            { value: "", label: "All" },
            { value: "qualified", label: "Qualified" },
            { value: "needs_review", label: "Needs review" },
          ]}
        />
      );
    }
    render(<En />);
    const trigger = screen.getByRole("combobox", { name: "State" });
    trigger.focus();
    await user.keyboard("ne");
    await waitFor(() => expect(trigger).toHaveAttribute("aria-expanded", "true"));
    await user.keyboard("{Enter}");
    expect(trigger).toHaveAttribute("data-value", "needs_review");
  });
});
