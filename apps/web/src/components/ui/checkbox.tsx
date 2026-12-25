"use client";

import {
  forwardRef,
  useEffect,
  useRef,
  type InputHTMLAttributes,
  type ReactNode,
} from "react";

export interface CheckboxProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  /** 自定义外观的说明文字；也可用 aria-label 仅提供无障碍名称。 */
  label?: ReactNode;
  /** 部分选中态（如批量选择只选了部分线索）。 */
  indeterminate?: boolean;
  /** 包裹层类名。 */
  wrapperClassName?: string;
}

/**
 * 自建复选框（CF-213）：保留原生 input 语义与 label 关联，外观由 CSS 绘制。
 *
 * indeterminate 仅能通过 DOM 属性设置，这里在挂载/更新时同步。
 */
export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { label, indeterminate = false, wrapperClassName, className, disabled, ...rest },
  ref,
) {
  const innerRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (innerRef.current) {
      innerRef.current.indeterminate = indeterminate;
      innerRef.current.setAttribute("data-indeterminate", indeterminate ? "true" : "false");
    }
  }, [indeterminate]);

  const input = (
    <input
      {...rest}
      ref={(node) => {
        innerRef.current = node;
        if (typeof ref === "function") {
          ref(node);
        } else if (ref) {
          ref.current = node;
        }
      }}
      type="checkbox"
      aria-checked={indeterminate ? "mixed" : rest.checked}
      className={["ui-checkbox-input", className ?? ""].filter(Boolean).join(" ")}
      disabled={disabled}
    />
  );

  const box = (
    <span
      className="ui-checkbox-box"
      data-state={indeterminate ? "indeterminate" : rest.checked ? "checked" : "unchecked"}
      aria-hidden="true"
    >
      {indeterminate ? (
        <svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round">
          <path d="M3.5 8h9" />
        </svg>
      ) : (
        <svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3 8.5l3.2 3.2L13 4.5" />
        </svg>
      )}
    </span>
  );

  if (label === undefined) {
    return (
      <span className={`ui-checkbox${wrapperClassName ? ` ${wrapperClassName}` : ""}`}>
        {input}
        {box}
      </span>
    );
  }

  return (
    <label className={`ui-checkbox${disabled ? " is-disabled" : ""}${wrapperClassName ? ` ${wrapperClassName}` : ""}`}>
      {input}
      {box}
      <span className="ui-checkbox-label">{label}</span>
    </label>
  );
});
