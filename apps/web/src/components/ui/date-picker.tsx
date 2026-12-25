"use client";

import {
  forwardRef,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type InputHTMLAttributes,
  type KeyboardEvent,
} from "react";

import { useI18n } from "@/components/i18n-provider";

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

function formatDateValue(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function parseDateValue(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value.trim());
  if (!match) {
    return null;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(year, month - 1, day);
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return null;
  }
  return date;
}

function parseTimeValue(value: string): string {
  const match = /[T ](\d{2}:\d{2})/.exec(value);
  return match?.[1] ?? "";
}

function sameDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

function addDays(date: Date, amount: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + amount);
}

function addMonths(date: Date, amount: number): Date {
  return new Date(date.getFullYear(), date.getMonth() + amount, 1);
}

export interface DatePickerProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange" | "defaultValue"> {
  /** 受控值：date 模式为 YYYY-MM-DD，datetime 模式为 YYYY-MM-DDTHH:mm。 */
  value: string;
  onChange: (value: string) => void;
  /** true 时使用 datetime-local 提交格式，并在弹层中附带时间输入。 */
  withTime?: boolean;
  /** 是否允许手动键入原始值，默认允许（保持与原生输入一致的提交体验）。 */
  allowTyping?: boolean;
}

/**
 * 自建日期 / 日期时间选择器（CF-213）：文本输入 + 自定义日历弹层。
 *
 * - 保留原生 `<input>` 的 name/value 提交格式（YYYY-MM-DD / YYYY-MM-DDTHH:mm）；
 * - 日历弹层支持方向键移动、PageUp/PageDown 切换月、Home/End 切换周首尾、Enter 选中、Esc 关闭；
 * - 提供「今天」与「清除」快捷操作，弹层可点击外部关闭。
 */
export const DatePicker = forwardRef<HTMLInputElement, DatePickerProps>(function DatePicker(
  {
    value,
    onChange,
    withTime = false,
    allowTyping = true,
    disabled,
    id,
    className,
    onKeyDown,
    placeholder,
    ...rest
  },
  ref,
) {
  const { t, locale } = useI18n();
  const reactId = useId();
  const inputId = id ?? `${reactId}-input`;
  const dialogId = `${reactId}-dialog`;
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [time, setTime] = useState("");

  const selectedDate = useMemo(() => parseDateValue(value), [value]);
  const [viewMonth, setViewMonth] = useState(() => {
    const base = selectedDate ?? new Date();
    return new Date(base.getFullYear(), base.getMonth(), 1);
  });
  const [focusDate, setFocusDate] = useState<Date>(() => {
    return selectedDate ?? new Date();
  });

  const today = useMemo(() => new Date(), []);

  function openCalendar() {
    if (disabled) {
      return;
    }
    const base = selectedDate ?? new Date();
    setViewMonth(new Date(base.getFullYear(), base.getMonth(), 1));
    setFocusDate(base);
    setTime(parseTimeValue(value) || "09:00");
    setOpen(true);
    // 打开后把焦点移到日历网格。
    setTimeout(() => gridRef.current?.focus(), 0);
  }

  function closeCalendar(restoreFocus = false) {
    setOpen(false);
    if (restoreFocus) {
      inputRef.current?.focus();
    }
  }

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    function onPointerDown(event: MouseEvent | TouchEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("touchstart", onPointerDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("touchstart", onPointerDown);
    };
  }, [open]);

  function commitDate(date: Date) {
    if (withTime) {
      const currentTime = parseTimeValue(value) || time || "09:00";
      onChange(`${formatDateValue(date)}T${currentTime}`);
    } else {
      onChange(formatDateValue(date));
    }
    closeCalendar(true);
  }

  // 42 格（6 行）月视图，周一为一周起点。
  const cells = useMemo(() => {
    const first = new Date(viewMonth.getFullYear(), viewMonth.getMonth(), 1);
    const weekdayOffset = (first.getDay() + 6) % 7;
    const start = addDays(first, -weekdayOffset);
    return Array.from({ length: 42 }, (_, index) => addDays(start, index));
  }, [viewMonth]);

  const weekdays = useMemo(() => {
    const formatter = new Intl.DateTimeFormat(locale, { weekday: "short" });
    // 2024-01-01 是周一。
    return Array.from({ length: 7 }, (_, index) =>
      formatter.format(new Date(2024, 0, 1 + index)),
    );
  }, [locale]);

  const monthLabel = useMemo(() => {
    return new Intl.DateTimeFormat(locale, { year: "numeric", month: "long" }).format(viewMonth);
  }, [locale, viewMonth]);

  const dayLabelFormatter = useMemo(
    () => new Intl.DateTimeFormat(locale, { year: "numeric", month: "long", day: "numeric" }),
    [locale],
  );

  function moveFocus(next: Date) {
    setFocusDate(next);
    setViewMonth(new Date(next.getFullYear(), next.getMonth(), 1));
  }

  function handleGridKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const { key } = event;
    let next: Date | null = null;
    if (key === "ArrowLeft") {
      next = addDays(focusDate, -1);
    } else if (key === "ArrowRight") {
      next = addDays(focusDate, 1);
    } else if (key === "ArrowUp") {
      next = addDays(focusDate, -7);
    } else if (key === "ArrowDown") {
      next = addDays(focusDate, 7);
    } else if (key === "Home") {
      next = addDays(focusDate, -((focusDate.getDay() + 6) % 7));
    } else if (key === "End") {
      next = addDays(focusDate, 6 - ((focusDate.getDay() + 6) % 7));
    } else if (key === "PageUp") {
      next = addMonths(focusDate, event.shiftKey ? -12 : -1);
    } else if (key === "PageDown") {
      next = addMonths(focusDate, event.shiftKey ? 12 : 1);
    } else if (key === "Enter" || key === " ") {
      event.preventDefault();
      commitDate(focusDate);
      return;
    } else if (key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeCalendar(true);
      return;
    } else {
      return;
    }
    event.preventDefault();
    moveFocus(next);
  }

  useEffect(() => {
    if (!open) {
      return;
    }
    // 重新渲染后保持网格焦点在当前高亮日期上。
    gridRef.current?.focus();
  }, [open, focusDate]);

  const displayPlaceholder =
    placeholder ?? (withTime ? "YYYY-MM-DDTHH:mm" : "YYYY-MM-DD");

  return (
    <div
      className={["ui-datepicker", className ?? ""].filter(Boolean).join(" ")}
      ref={rootRef}
      data-open={open ? "true" : undefined}
    >
      <div className="ui-datepicker-field">
        <input
          {...rest}
          ref={(node) => {
            inputRef.current = node;
            if (typeof ref === "function") {
              ref(node);
            } else if (ref) {
              ref.current = node;
            }
          }}
          id={inputId}
          type="text"
          className="ui-datepicker-input"
          inputMode="numeric"
          autoComplete="off"
          spellCheck={false}
          readOnly={!allowTyping}
          disabled={disabled}
          placeholder={displayPlaceholder}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            onKeyDown?.(event);
            if (event.defaultPrevented) {
              return;
            }
            if (event.key === "ArrowDown" && event.altKey) {
              event.preventDefault();
              openCalendar();
            }
          }}
        />
        <button
          type="button"
          className="ui-datepicker-trigger"
          aria-label={t("common.datePicker.open")}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={open ? dialogId : undefined}
          disabled={disabled}
          onClick={() => {
            if (open) {
              closeCalendar(false);
            } else {
              openCalendar();
            }
          }}
        >
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="3" y="4.5" width="18" height="16" rx="2.5" />
            <path d="M3 9h18M8 2.5v4M16 2.5v4" />
          </svg>
        </button>
      </div>
      {open ? (
        <div className="ui-datepicker-popover" id={dialogId} role="dialog" aria-label={t("common.datePicker.label")}>
          <div className="ui-datepicker-head">
            <button
              type="button"
              className="ui-datepicker-nav"
              aria-label={t("common.datePicker.prevMonth")}
              onClick={() => moveFocus(addMonths(viewMonth, -1))}
            >
              <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M15 18l-6-6 6-6" />
              </svg>
            </button>
            <span className="ui-datepicker-title" aria-live="polite">
              {monthLabel}
            </span>
            <button
              type="button"
              className="ui-datepicker-nav"
              aria-label={t("common.datePicker.nextMonth")}
              onClick={() => moveFocus(addMonths(viewMonth, 1))}
            >
              <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M9 18l6-6-6-6" />
              </svg>
            </button>
          </div>
          <div className="ui-datepicker-weekdays" aria-hidden="true">
            {weekdays.map((weekday) => (
              <span key={weekday}>{weekday}</span>
            ))}
          </div>
          <div
            ref={gridRef}
            className="ui-datepicker-grid"
            role="grid"
            tabIndex={0}
            aria-label={monthLabel}
            onKeyDown={handleGridKeyDown}
          >
            {cells.map((date) => {
              const outside = date.getMonth() !== viewMonth.getMonth();
              const selected = selectedDate ? sameDay(date, selectedDate) : false;
              const isToday = sameDay(date, today);
              const focused = sameDay(date, focusDate);
              return (
                <button
                  key={formatDateValue(date)}
                  type="button"
                  role="gridcell"
                  tabIndex={focused ? 0 : -1}
                  className={[
                    "ui-datepicker-day",
                    outside ? "is-outside" : "",
                    selected ? "is-selected" : "",
                    isToday ? "is-today" : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  aria-label={dayLabelFormatter.format(date)}
                  aria-selected={selected}
                  data-date={formatDateValue(date)}
                  onClick={() => commitDate(date)}
                  onMouseEnter={() => setFocusDate(date)}
                >
                  {date.getDate()}
                </button>
              );
            })}
          </div>
          {withTime ? (
            <label className="ui-datepicker-time">
              <span>{t("common.datePicker.time")}</span>
              <input
                type="time"
                value={time || parseTimeValue(value) || "09:00"}
                onChange={(event) => {
                  const nextTime = event.target.value || "09:00";
                  setTime(nextTime);
                  if (selectedDate) {
                    onChange(`${formatDateValue(selectedDate)}T${nextTime}`);
                  }
                }}
              />
            </label>
          ) : null}
          <div className="ui-datepicker-foot">
            <button
              type="button"
              className="ui-datepicker-foot-button"
              onClick={() => onChange(withTime ? `${formatDateValue(new Date())}T${time || "09:00"}` : formatDateValue(new Date()))}
            >
              {t("common.datePicker.today")}
            </button>
            <button
              type="button"
              className="ui-datepicker-foot-button"
              onClick={() => {
                onChange("");
                closeCalendar(true);
              }}
            >
              {t("common.datePicker.clear")}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
});
