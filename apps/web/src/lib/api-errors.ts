import { ApiError, NetworkError } from "@clientflow/api-client";

import { tr } from "@/lib/i18n/translate";

export type ErrorKind = "unauthorized" | "forbidden" | "network" | "unknown";

export interface ErrorPresentation {
  kind: ErrorKind;
  title: string;
  message: string;
  /** 建议用户采取的下一步。 */
  action: "sign-in" | "contact-admin" | "retry";
}

/**
 * 把 API 错误翻译成给用户看的文案。
 *
 * 401 与 403 必须给出不同提示：前者说明会话失效、需要重新登录，后者说明
 * 已登录但当前角色没有权限。两者的处理动作也不同，不能合并成一句「加载失败」。
 */
export function presentApiError(error: unknown): ErrorPresentation {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return {
        kind: "unauthorized",
        title: tr("errors.api.unauthorized.title"),
        message: tr("errors.api.unauthorized.message"),
        action: "sign-in",
      };
    }
    if (error.status === 403) {
      return {
        kind: "forbidden",
        title: tr("errors.api.forbidden.title"),
        message: tr("errors.api.forbidden.message"),
        action: "contact-admin",
      };
    }
    return {
      kind: "unknown",
      title: tr("errors.api.unknown.title"),
      message: error.message || tr("errors.api.unknown.message", { status: error.status }),
      action: "retry",
    };
  }

  if (error instanceof NetworkError) {
    return {
      kind: "network",
      title: tr("errors.api.network.title"),
      message: tr("errors.api.network.message"),
      action: "retry",
    };
  }

  return {
    kind: "unknown",
    title: tr("errors.api.fallback.title"),
    message: tr("errors.api.fallback.message"),
    action: "retry",
  };
}
