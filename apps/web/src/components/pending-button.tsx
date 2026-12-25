"use client";

import type { ComponentPropsWithRef, ReactNode } from "react";

export type PendingButtonVariant = "primary" | "secondary" | "ghost" | "danger";

export interface PendingButtonProps extends Omit<ComponentPropsWithRef<"button">, "type"> {
  /** 为 true 时展示 spinner、禁用按钮并标记 aria-busy。 */
  pending?: boolean;
  /** 进行中替换的文案；缺省沿用原始文案。 */
  pendingLabel?: ReactNode;
  variant?: PendingButtonVariant;
  type?: "button" | "submit" | "reset";
  children: ReactNode;
}

/**
 * 统一的异步操作按钮（CF-210）。
 *
 * pending 时保留原按钮宽度（spinner + 文案），同时禁用点击与
 * aria-busy 播报，避免各页面各自拼凑加载态。
 */
export function PendingButton({
  pending = false,
  pendingLabel,
  variant = "primary",
  type = "button",
  disabled,
  className,
  children,
  ...rest
}: PendingButtonProps) {
  const classes = [`button-${variant}`, pending ? "button-pending" : "", className ?? ""]
    .filter(Boolean)
    .join(" ");

  return (
    <button
      {...rest}
      type={type}
      className={classes}
      disabled={disabled || pending}
      aria-busy={pending || undefined}
    >
      {pending ? <span className="button-spinner" aria-hidden="true" /> : null}
      <span className="button-label">{pending && pendingLabel ? pendingLabel : children}</span>
    </button>
  );
}
