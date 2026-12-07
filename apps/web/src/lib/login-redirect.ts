/**
 * 登录后回到原目标。
 *
 * 登录通过整页跳转到 ``/auth/login`` 完成，页面状态会丢失，因此把目标路径
 * 暂存在 ``sessionStorage``。整个 mock 登录流程都经过 Next.js 同源代理，
 * 所以存储在同一 origin 内可用。
 */
export const LOGIN_NEXT_STORAGE_KEY = "clientflow:login-next";

/** 只接受站内相对路径，拒绝协议相对 URL（``//evil.test``）与反斜杠变体。 */
export function safeNextPath(value: string | null | undefined): string | null {
  if (!value) {
    return null;
  }
  if (!value.startsWith("/") || value.startsWith("//")) {
    return null;
  }
  if (value.includes("\\")) {
    return null;
  }
  return value;
}

export function rememberLoginTarget(value: string | null | undefined): void {
  const target = safeNextPath(value);
  if (target) {
    window.sessionStorage.setItem(LOGIN_NEXT_STORAGE_KEY, target);
  }
}

export function consumeLoginTarget(): string | null {
  const target = safeNextPath(window.sessionStorage.getItem(LOGIN_NEXT_STORAGE_KEY));
  window.sessionStorage.removeItem(LOGIN_NEXT_STORAGE_KEY);
  return target;
}
