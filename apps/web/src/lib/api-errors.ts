import { ApiError, NetworkError } from "@clientflow/api-client";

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
        title: "登录已过期",
        message: "你的登录状态已失效，请重新登录后继续。",
        action: "sign-in",
      };
    }
    if (error.status === 403) {
      return {
        kind: "forbidden",
        title: "没有访问权限",
        message: "当前工作区角色无权查看此内容，请联系管理员调整权限。",
        action: "contact-admin",
      };
    }
    return {
      kind: "unknown",
      title: "请求失败",
      message: error.message || `服务返回了意外状态（HTTP ${error.status}）。`,
      action: "retry",
    };
  }

  if (error instanceof NetworkError) {
    return {
      kind: "network",
      title: "无法连接服务",
      message: "请确认后端服务已经启动，然后重试。",
      action: "retry",
    };
  }

  return {
    kind: "unknown",
    title: "加载失败",
    message: "发生了未预期的错误，请稍后重试。",
    action: "retry",
  };
}
