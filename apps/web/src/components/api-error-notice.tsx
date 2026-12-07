"use client";

import Link from "next/link";

import { presentApiError } from "@/lib/api-errors";

export interface ApiErrorNoticeProps {
  error: unknown;
  onRetry?: () => void;
}

/**
 * 统一的 API 错误提示。
 *
 * 401 文案引导重新登录，403 文案说明角色权限不足，两者视觉与动作都不同。
 */
export function ApiErrorNotice({ error, onRetry }: ApiErrorNoticeProps) {
  const presentation = presentApiError(error);

  return (
    <div className={`api-error api-error-${presentation.kind}`} role="alert">
      <strong>{presentation.title}</strong>
      <p>{presentation.message}</p>
      {presentation.action === "sign-in" ? (
        <Link href="/login">重新登录</Link>
      ) : null}
      {presentation.action === "contact-admin" ? (
        <span className="api-error-hint">请联系工作区管理员。</span>
      ) : null}
      {presentation.action === "retry" && onRetry ? (
        <button type="button" onClick={onRetry}>
          重试
        </button>
      ) : null}
    </div>
  );
}
