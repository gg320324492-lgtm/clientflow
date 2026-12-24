"use client";

import Link from "next/link";

import { useI18n } from "@/components/i18n-provider";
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
  const { t } = useI18n();
  const presentation = presentApiError(error);

  return (
    <div className={`api-error api-error-${presentation.kind}`} role="alert">
      <strong>{presentation.title}</strong>
      <p>{presentation.message}</p>
      {presentation.action === "sign-in" ? (
        <Link href="/login">{t("errors.notice.signIn")}</Link>
      ) : null}
      {presentation.action === "contact-admin" ? (
        <span className="api-error-hint">{t("errors.notice.contactAdmin")}</span>
      ) : null}
      {presentation.action === "retry" && onRetry ? (
        <button type="button" onClick={onRetry}>
          {t("errors.notice.retry")}
        </button>
      ) : null}
    </div>
  );
}
