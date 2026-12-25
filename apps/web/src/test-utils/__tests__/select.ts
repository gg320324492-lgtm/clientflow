import { within } from "@testing-library/react";

/**
 * 测试辅助：打开 CF-213 自建 Select 并选择指定选项。
 * `valueOrLabel` 可传选项的 value（data-value）或展示文案。
 */
export interface ClickTarget {
  click(element: Element): Promise<unknown>;
}

export async function chooseOption(
  user: ClickTarget,
  trigger: HTMLElement,
  valueOrLabel: string,
): Promise<void> {
  await user.click(trigger);
  const listId = trigger.getAttribute("aria-controls");
  const listbox = listId ? document.getElementById(listId) : null;
  if (!listbox) {
    throw new Error("Select 未展开：找不到 listbox");
  }
  const options = within(listbox).getAllByRole("option");
  const target =
    options.find((option) => option.getAttribute("data-value") === valueOrLabel) ??
    options.find((option) => (option.textContent ?? "").trim() === valueOrLabel) ??
    options.find((option) => (option.textContent ?? "").includes(valueOrLabel));
  if (!target) {
    throw new Error(`找不到选项：${valueOrLabel}`);
  }
  await user.click(target);
}

/** 打开 Select 并返回其 listbox 容器，便于断言选项集合。 */
export function openSelectListbox(trigger: HTMLElement): HTMLElement {
  const listId = trigger.getAttribute("aria-controls");
  const listbox = listId ? document.getElementById(listId) : null;
  if (!listbox) {
    throw new Error("Select 未展开：找不到 listbox");
  }
  return listbox;
}
