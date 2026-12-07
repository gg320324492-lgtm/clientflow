import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { AuthGuard } from "@/components/auth-guard";
import { ResumeAfterLogin } from "@/components/resume-after-login";
import { SessionProvider } from "@/components/session-provider";

/**
 * 受保护路由组。
 *
 * 未登录用户不会渲染任何工作区内容：AuthGuard 在会话确认前只显示加载态，
 * 401 时跳转登录页，403 时显示无权限提示。
 */
export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <AuthGuard>
        <ResumeAfterLogin />
        <AppShell>{children}</AppShell>
      </AuthGuard>
    </SessionProvider>
  );
}
