"use client";

import {
  forwardRef,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
} from "react";

export interface SelectOption {
  value: string;
  label: ReactNode;
  /** 供 typeahead 与无障碍名称匹配的纯文本；缺省从 label 推导。 */
  text?: string;
  disabled?: boolean;
}

export interface SelectProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onChange" | "value" | "type" | "children"> {
  value: string;
  onChange: (value: string) => void;
  options: readonly SelectOption[];
  name?: string;
  placeholder?: string;
  invalid?: boolean;
  /** 弹出列表的对齐方向，默认左对齐。 */
  align?: "start" | "end";
}

function optionText(option: SelectOption | undefined): string {
  if (!option) {
    return "";
  }
  if (option.text !== undefined) {
    return option.text;
  }
  return typeof option.label === "string" || typeof option.label === "number"
    ? String(option.label)
    : option.value;
}

/**
 * 自建下拉选择（CF-213）：button 触发 + listbox 弹层，参考 Radix Select 的键盘与 aria 行为。
 *
 * - 触发按钮 `role="combobox"`，携带 aria-expanded / aria-controls / aria-activedescendant；
 * - ↑↓ Home End 移动高亮，Enter / Space 选中，Esc 关闭并把焦点还给触发按钮；
 * - 可打印字符做 typeahead；点击外部关闭；隐藏 input 保留表单 name/value 行为。
 */
export const Select = forwardRef<HTMLButtonElement, SelectProps>(function Select(
  {
    value,
    onChange,
    options,
    name,
    placeholder = "",
    invalid = false,
    align = "start",
    className,
    disabled,
    id,
    onClick,
    onKeyDown,
    ...rest
  },
  ref,
) {
  const reactId = useId();
  const triggerId = id ?? `${reactId}-trigger`;
  const listboxId = `${reactId}-listbox`;
  const optionId = (index: number) => `${reactId}-option-${index}`;

  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [typeahead, setTypeahead] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const typeaheadTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const typeaheadBuffer = useRef("");

  const selectedIndex = useMemo(
    () => options.findIndex((option) => option.value === value),
    [options, value],
  );
  const selectedOption = selectedIndex >= 0 ? options[selectedIndex] : undefined;

  function enabledIndex(from: number, step: 1 | -1): number {
    if (options.length === 0) {
      return -1;
    }
    let index = from;
    for (let count = 0; count < options.length; count += 1) {
      index = (index + step + options.length) % options.length;
      if (!options[index]?.disabled) {
        return index;
      }
    }
    return -1;
  }

  function openList(startIndex?: number) {
    if (disabled) {
      return;
    }
    const initial =
      startIndex !== undefined
        ? startIndex
        : selectedIndex >= 0 && !options[selectedIndex]?.disabled
          ? selectedIndex
          : enabledIndex(-1, 1);
    setActiveIndex(initial);
    setOpen(true);
  }

  function closeList(restoreFocus = false) {
    setOpen(false);
    setActiveIndex(-1);
    if (restoreFocus) {
      rootRef.current?.querySelector<HTMLButtonElement>("button[role='combobox']")?.focus();
    }
  }

  function commit(index: number) {
    const option = options[index];
    if (!option || option.disabled) {
      return;
    }
    if (option.value !== value) {
      onChange(option.value);
    }
    closeList(true);
  }

  // 点击外部关闭。
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    function onPointerDown(event: MouseEvent | TouchEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
        setActiveIndex(-1);
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("touchstart", onPointerDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("touchstart", onPointerDown);
    };
  }, [open]);

  // 高亮项滚入可视区域。
  useEffect(() => {
    if (!open || activeIndex < 0) {
      return;
    }
    const node = listRef.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`);
    node?.scrollIntoView?.({ block: "nearest" });
  }, [open, activeIndex]);

  useEffect(
    () => () => {
      if (typeaheadTimer.current) {
        clearTimeout(typeaheadTimer.current);
      }
    },
    [],
  );

  function handleTypeahead(char: string, base: number) {
    if (typeaheadTimer.current) {
      clearTimeout(typeaheadTimer.current);
    }
    typeaheadBuffer.current += char.toLowerCase();
    setTypeahead(typeaheadBuffer.current);
    typeaheadTimer.current = setTimeout(() => {
      typeaheadBuffer.current = "";
      setTypeahead("");
    }, 600);
    const query = typeaheadBuffer.current;
    // 重复同一字符时从下一项开始轮转；多字符则匹配前缀。
    const repeated = query.length > 1 && [...query].every((c) => c === query[0]);
    const effective = repeated ? query[0]! : query;
    const start = repeated ? base : base;
    for (let offset = repeated ? 1 : 0; offset <= options.length; offset += 1) {
      const index = (start + offset) % options.length;
      const option = options[index];
      if (!option || option.disabled) {
        continue;
      }
      if (optionText(option).toLowerCase().startsWith(effective)) {
        if (open) {
          setActiveIndex(index);
        } else {
          setActiveIndex(index);
          setOpen(true);
        }
        return;
      }
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    onKeyDown?.(event);
    if (event.defaultPrevented) {
      return;
    }
    const { key } = event;
    if (!open) {
      if (key === "ArrowDown" || key === "ArrowUp" || key === "Enter" || key === " ") {
        event.preventDefault();
        if (key === "ArrowUp") {
          openList(options.length > 0 ? enabledIndex(0, -1) : -1);
        } else {
          openList();
        }
        return;
      }
      if (key === "Home" || key === "End") {
        event.preventDefault();
        openList(key === "Home" ? enabledIndex(-1, 1) : enabledIndex(0, -1));
        return;
      }
    } else {
      switch (key) {
        case "ArrowDown":
          event.preventDefault();
          setActiveIndex((current) => enabledIndex(current, 1));
          return;
        case "ArrowUp":
          event.preventDefault();
          setActiveIndex((current) => enabledIndex(current, -1));
          return;
        case "Home":
          event.preventDefault();
          setActiveIndex(enabledIndex(-1, 1));
          return;
        case "End":
          event.preventDefault();
          setActiveIndex(enabledIndex(0, -1));
          return;
        case "Enter":
          event.preventDefault();
          if (activeIndex >= 0) {
            commit(activeIndex);
          }
          return;
        case " ":
          event.preventDefault();
          if (activeIndex >= 0) {
            commit(activeIndex);
          }
          return;
        case "Escape":
          event.preventDefault();
          event.stopPropagation();
          closeList(true);
          return;
        case "Tab":
          closeList(false);
          return;
        default:
          break;
      }
    }
    if (key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      handleTypeahead(key, activeIndex >= 0 ? activeIndex : selectedIndex);
    }
  }

  const classes = ["ui-select", className ?? ""].filter(Boolean).join(" ");

  return (
    <div className={classes} ref={rootRef} data-open={open ? "true" : undefined}>
      {name ? <input type="hidden" name={name} value={value} /> : null}
      <button
        {...rest}
        ref={ref}
        id={triggerId}
        type="button"
        role="combobox"
        className="ui-select-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-activedescendant={open && activeIndex >= 0 ? optionId(activeIndex) : undefined}
        aria-invalid={invalid || undefined}
        data-value={value}
        disabled={disabled}
        onClick={(event) => {
          onClick?.(event);
          if (event.defaultPrevented) {
            return;
          }
          if (open) {
            closeList(false);
          } else {
            openList();
          }
        }}
        onKeyDown={handleKeyDown}
      >
        <span className={`ui-select-value${selectedOption ? "" : " is-placeholder"}`}>
          {selectedOption ? selectedOption.label : placeholder}
        </span>
        <span className="ui-select-caret" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M6 9l6 6 6-6" />
          </svg>
        </span>
      </button>
      {open ? (
        <ul
          ref={listRef}
          id={listboxId}
          role="listbox"
          className={`ui-select-list${align === "end" ? " is-end" : ""}`}
          aria-labelledby={triggerId}
          data-typeahead={typeahead || undefined}
        >
          {options.map((option, index) => {
            const selected = option.value === value;
            return (
              <li
                key={option.value === "" ? `__empty__${index}` : option.value}
                id={optionId(index)}
                role="option"
                data-index={index}
                data-value={option.value}
                aria-selected={selected}
                aria-disabled={option.disabled || undefined}
                className={[
                  "ui-select-option",
                  selected ? "is-selected" : "",
                  index === activeIndex ? "is-active" : "",
                  option.disabled ? "is-disabled" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => {
                  if (!option.disabled) {
                    setActiveIndex(index);
                  }
                }}
                onClick={(event) => {
                  // 选项弹层可能位于 <label> 内：阻止 label 把点击再次转发给触发按钮。
                  event.preventDefault();
                  commit(index);
                }}
              >
                <span className="ui-select-option-label">{option.label}</span>
                {selected ? (
                  <svg className="ui-select-check" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M5 12.5l4.5 4.5L19 7.5" />
                  </svg>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
});
