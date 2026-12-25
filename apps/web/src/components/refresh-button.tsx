"use client";

import { useI18n } from "@/components/i18n-provider";

export interface RefreshButtonProps {
  onClick: () => void;
  /** 为 true 时图标持续旋转并禁用按钮，避免重复请求。 */
  pending?: boolean;
  className?: string;
}

/**
 * 刷新按钮（CF-211）。
 *
 * 自动化状态页的两个「刷新」原先只是无图标的 ghost 文本，和普通链接难以区分；
 * 这里统一为 ghost 按钮 + 刷新图标，加载时图标旋转。文案走 i18n（common.refresh）。
 */
export function RefreshButton({ onClick, pending = false, className }: RefreshButtonProps) {
  const { t } = useI18n();
  const label = t("common.refresh");
  return (
    <button
      type="button"
      className={["button-ghost", "refresh-button", className].filter(Boolean).join(" ")}
      onClick={onClick}
      disabled={pending}
      aria-label={label}
      data-pending={pending ? "true" : undefined}
    >
      <span className="refresh-button-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M20 11a8 8 0 1 0-2.34 5.66" />
          <path d="M20 4v7h-7" />
        </svg>
      </span>
      <span>{label}</span>
    </button>
  );
}