"use client";

import { ApiError } from "@clientflow/api-client";
import Link from "next/link";

import { ErrorState } from "@/components/async-state";
import { useI18n } from "@/components/i18n-provider";
import { presentApiError } from "@/lib/api-errors";
import { tr } from "@/lib/i18n/translate";

export type IntegrationErrorContext = "load" | "action";

export interface IntegrationErrorView {
  kind: "unauthorized" | "forbidden" | "network" | "unknown";
  title: string;
  message: string;
  /** 建议用户采取的下一步。 */
  nextStep: "sign-in" | "contact-admin" | "retry";
}

/**
 * 把服务端错误翻译成中文提示（CF-077；CF-075 复用同一约定）。
 *
 * 403 永远不会被吞掉：无论来自列表加载还是写操作，都返回「没有权限」提示。
 * 前端的权限过滤只是体验优化，真正的拒绝由服务端 403 决定，这里负责把它
 * 如实渲染出来。返回 ``null`` 只表示没有错误需要展示。
 *
 * ``subject`` 只替换加载语境下「无权查看……」里的对象名（默认「集成设置」，
 * 自动化状态页传「自动化状态」），分类、标题与下一步保持同一套。
 */
export function describeIntegrationError(
  error: unknown,
  context: IntegrationErrorContext,
  subject?: string,
): IntegrationErrorView | null {
  if (error === null || error === undefined) {
    return null;
  }

  // CF-211：403 并非都是「没有权限」——CSRF 校验失败（问题码 csrf_failed）
  // 是会话/页面过期导致的安全校验失败，刷新页面即可恢复，不能误导用户去找管理员。
  if (error instanceof ApiError && error.status === 403 && error.code === "csrf_failed") {
    return {
      kind: "forbidden",
      title: tr("errors.integration.csrf.title"),
      message: tr("errors.integration.csrf.message"),
      nextStep: "retry",
    };
  }

  if (error instanceof ApiError && error.status === 403) {
    return {
      kind: "forbidden",
      title: tr(
        context === "action"
          ? "errors.integration.forbiddenAction.title"
          : "errors.integration.forbiddenLoad.title",
      ),
      message:
        context === "action"
          ? tr("errors.integration.forbiddenAction.message")
          : tr("errors.integration.forbiddenLoad.message", {
              subject: subject ?? tr("errors.integration.defaultSubject"),
            }),
      nextStep: "contact-admin",
    };
  }

  if (error instanceof ApiError && error.status === 422) {
    // 校验失败的 problem 体可能带上后端校验器收到的输入值；这里只给中文提示，
    // 不渲染原始响应体，避免任何输入被回显到页面上。
    return {
      kind: "unknown",
      title: tr("errors.integration.validation.title"),
      message: tr("errors.integration.validation.message"),
      nextStep: "retry",
    };
  }

  const base = presentApiError(error);
  return {
    kind: base.kind,
    title: base.title,
    message: base.message,
    nextStep: base.action,
  };
}

export interface IntegrationErrorNoticeProps {
  error: unknown;
  /** ``load`` 用于列表加载，``action`` 用于写操作；两者的 403 文案不同。 */
  context: IntegrationErrorContext;
  /** 加载语境下「无权查看……」的对象名，默认「集成设置」。 */
  subject?: string;
  onRetry?: () => void;
}

/** 行内错误提示（``role="alert"``），用于写操作与局部加载失败。 */
export function IntegrationErrorNotice({
  error,
  context,
  subject,
  onRetry,
}: IntegrationErrorNoticeProps) {
  const { t } = useI18n();
  const view = describeIntegrationError(error, context, subject);
  if (!view) {
    return null;
  }

  return (
    <div className={`api-error api-error-${view.kind}`} role="alert">
      <strong>{view.title}</strong>
      <p>{view.message}</p>
      {view.nextStep === "sign-in" ? <Link href="/login">{t("errors.notice.signIn")}</Link> : null}
      {view.nextStep === "contact-admin" ? (
        <span className="api-error-hint">{t("errors.notice.forbiddenHint")}</span>
      ) : null}
      {view.nextStep === "retry" && onRetry ? (
        <button type="button" onClick={onRetry}>
          {t("errors.notice.retry")}
        </button>
      ) : null}
    </div>
  );
}

export interface IntegrationLoadErrorProps {
  error: unknown;
  /** 加载语境下「无权查看……」的对象名，默认「集成设置」。 */
  subject?: string;
  onRetry?: () => void;
}

/** 整块加载失败，复用既有 ``ErrorState`` 的错误模式。 */
export function IntegrationLoadError({ error, subject, onRetry }: IntegrationLoadErrorProps) {
  const { t } = useI18n();
  const view = describeIntegrationError(error, "load", subject);
  if (!view) {
    return null;
  }

  return (
    <ErrorState
      title={view.title}
      description={view.message}
      action={
        view.nextStep === "sign-in" ? (
          <Link href="/login">{t("errors.notice.signIn")}</Link>
        ) : view.nextStep === "retry" && onRetry ? (
          <button type="button" onClick={onRetry}>
            {t("errors.notice.retry")}
          </button>
        ) : undefined
      }
    />
  );
}
