"use client";

import type { ReactNode } from "react";

import { useI18n } from "@/components/i18n-provider";

export interface LoadingStateProps {
  label?: string;
}

/** 可复用加载态。``role="status"`` 让屏幕阅读器感知异步进展。 */
export function LoadingState({ label }: LoadingStateProps) {
  const { t } = useI18n();
  return (
    <div className="state state-loading" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <p>{label ?? t("common.loading")}</p>
    </div>
  );
}

export interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
}

/** 可复用空态。 */
export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="state state-empty">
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
      <h3>{title}</h3>
      <p>{description}</p>
      {action ? <div className="state-action">{action}</div> : null}
    </div>
  );
}
