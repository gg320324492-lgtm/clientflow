"use client";

import type { ReactNode } from "react";

import { useI18n } from "@/components/i18n-provider";

/** 可复用旋转指示器（CF-210）。 */
export function Spinner({ className }: { className?: string }) {
  return <span className={["spinner", className].filter(Boolean).join(" ")} aria-hidden="true" />;
}

/** 可复用骨架行（CF-210）。 */
export function SkeletonLines({ lines = 3 }: { lines?: number }) {
  return (
    <span className="state-skeleton" aria-hidden="true">
      {Array.from({ length: Math.max(1, lines) }, (_, index) => (
        <span className="skeleton-line" key={index} />
      ))}
    </span>
  );
}

export interface LoadingStateProps {
  label?: string;
  /** 骨架屏行数；默认 3 行。 */
  lines?: number;
}

/** 轻量骨架屏 + 状态文本。``role="status"`` 让屏幕阅读器感知异步进展。 */
export function LoadingState({ label, lines = 3 }: LoadingStateProps) {
  const { t } = useI18n();
  return (
    <div className="state state-loading" role="status" aria-live="polite">
      <SkeletonLines lines={lines} />
      <span className="state-loading-label">
        <Spinner />
        <span>{label ?? t("common.loading")}</span>
      </span>
    </div>
  );
}

export interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
  /** 自定义图标；默认使用收件箱线性图标。 */
  icon?: ReactNode;
}

function DefaultEmptyIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="22"
      height="22"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M4 13l2.5-8h11L20 13" />
      <path d="M4 13v6h16v-6h-5l-1.5 2.5h-3L9 13z" />
    </svg>
  );
}

/** 可复用空态：图标 + 标题 + 一句说明 + 可选主操作。 */
export function EmptyState({ title, description, action, icon }: EmptyStateProps) {
  return (
    <div className="state state-empty">
      <span className="state-icon" aria-hidden="true">
        {icon ?? <DefaultEmptyIcon />}
      </span>
      <h3>{title}</h3>
      {description ? <p>{description}</p> : null}
      {action ? <div className="state-action">{action}</div> : null}
    </div>
  );
}

export interface ErrorStateProps {
  title: string;
  description: string;
  action?: ReactNode;
}

/** 可复用错误态；重试按钮由调用方通过 ``action`` 传入。 */
export function ErrorState({ title, description, action }: ErrorStateProps) {
  return (
    <div className="state state-error" role="alert">
      <span className="state-icon" aria-hidden="true">
        <svg
          viewBox="0 0 24 24"
          width="22"
          height="22"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8v5M12 16h.01" />
        </svg>
      </span>
      <h3>{title}</h3>
      <p>{description}</p>
      {action ? <div className="state-action">{action}</div> : null}
    </div>
  );
}
