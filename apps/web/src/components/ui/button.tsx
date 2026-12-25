"use client";

import type { ComponentPropsWithRef, ReactNode } from "react";

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "outline"
  | "ghost"
  | "destructive";

export type ButtonSize = "sm" | "md";

export interface ButtonProps extends ComponentPropsWithRef<"button"> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** 仅图标按钮：正方形尺寸（配合 aria-label 使用）。 */
  icon?: boolean;
  type?: "button" | "submit" | "reset";
  children: ReactNode;
}

/**
 * 基础按钮原语（CF-213）：与 PendingButton 共用 `.button-*` 样式与尺寸。
 */
export function Button({
  variant = "primary",
  size = "md",
  icon = false,
  type = "button",
  className,
  children,
  ...rest
}: ButtonProps) {
  const classes = [
    "ui-button",
    `button-${variant}`,
    size === "sm" ? "button-sm" : "",
    icon ? "button-icon" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button {...rest} type={type} className={classes}>
      {children}
    </button>
  );
}
