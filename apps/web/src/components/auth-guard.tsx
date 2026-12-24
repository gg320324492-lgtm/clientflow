"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { useI18n } from "@/components/i18n-provider";

import { ErrorState, LoadingState } from "@/components/async-state";
import { presentApiError } from "@/lib/api-errors";
import { useSession } from "@/components/session-provider";

export interface AuthGuardProps {
  children: ReactNode;
}

/**
 * 受保护路由的边界。
 *
 * - 未登录：跳转 ``/login`` 并用 ``next`` 记住原目标；
 * - 403：留在原地显示「没有访问权限」，不跳转登录页；
 * - 加载或网络失败：显示加载态或可重试错误态。
 */
export function AuthGuard({ children }: AuthGuardProps) {
  const { status, error, retry } = useSession();
  const { t } = useI18n();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (status !== "unauthenticated") {
      return;
    }
    const search = typeof window === "undefined" ? "" : window.location.search;
    const target = `${pathname}${search}`;
    router.replace(`/login?next=${encodeURIComponent(target)}`);
  }, [status, pathname, router]);

  if (status === "loading") {
    return <LoadingState label={t("auth.guard.checking")} />;
  }

  if (status === "unauthenticated") {
    return <LoadingState label={t("auth.guard.redirecting")} />;
  }

  if (status === "forbidden") {
    const presentation = presentApiError(error);
    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={<a href="/login">{t("auth.guard.switchAccount")}</a>}
      />
    );
  }

  if (status === "error") {
    const presentation = presentApiError(error);
    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={<button onClick={retry}>{t("common.retry")}</button>}
      />
    );
  }

  return <>{children}</>;
}
