"use client";

import { useEffect, useRef, useState, type MouseEvent } from "react";

import { useI18n } from "@/components/i18n-provider";
import { useToast } from "@/components/toast-provider";

export interface CopyButtonProps {
  /** 要复制的完整值（例如 UUID、版本号或端点键）。 */
  value: string;
  /** 可选的上下文名称，写入 title 帮助定位。 */
  label?: string;
  className?: string;
}

/** 写入剪贴板；优先使用 Clipboard API，失败时退回临时 textarea。 */
async function writeClipboard(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 继续尝试回退方案。
  }
  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand?.("copy") ?? false;
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

/** 复制按钮（CF-207）：成功后短暂显示「已复制」并给出 toast 反馈。 */
export function CopyButton({ value, label, className }: CopyButtonProps) {
  const { t } = useI18n();
  const { notify } = useToast();
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timer.current !== null) {
        window.clearTimeout(timer.current);
      }
    },
    [],
  );

  async function handleClick(event: MouseEvent<HTMLButtonElement>) {
    event.preventDefault();
    event.stopPropagation();
    const ok = await writeClipboard(value);
    if (ok) {
      setCopied(true);
      notify(t("common.copied"), "success");
      if (timer.current !== null) {
        window.clearTimeout(timer.current);
      }
      timer.current = window.setTimeout(() => setCopied(false), 1800);
    } else {
      notify(t("common.copyFailed"), "error");
    }
  }

  return (
    <button
      type="button"
      className={["copy-button", className].filter(Boolean).join(" ")}
      onClick={handleClick}
      aria-label={label ? `${t("common.copy")} ${label}` : t("common.copy")}
      title={label ? `${t("common.copy")} · ${label}` : t("common.copy")}
      data-copied={copied ? "true" : undefined}
    >
      <svg
        className="copy-button-icon"
        viewBox="0 0 24 24"
        width="14"
        height="14"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        {copied ? (
          <path d="M5 12l5 5L20 7" />
        ) : (
          <>
            <rect x="9" y="9" width="11" height="11" rx="2" />
            <path d="M5 15V6a2 2 0 012-2h9" />
          </>
        )}
      </svg>
      <span className="copy-button-text">{copied ? t("common.copied") : t("common.copy")}</span>
    </button>
  );
}
