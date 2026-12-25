"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { AppNav } from "@/components/app-nav";
import { useI18n } from "@/components/i18n-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { LogoutButton } from "@/components/logout-button";
import { useSession } from "@/components/session-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { ToastProvider } from "@/components/toast-provider";
import { ROLE_LABELS } from "@/lib/navigation";

export interface AppShellProps {
  children: ReactNode;
}

/** 账号头像首字母。 */
function accountInitial(email: string | undefined): string {
  const trimmed = email?.trim() ?? "";
  return trimmed ? trimmed[0]!.toUpperCase() : "?";
}

/** 登录后的应用外壳：顶栏工作区上下文 + 主导航 + 内容区。 */
export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const { user, tenant, permissions } = useSession();
  const { t } = useI18n();
  const email = user?.email;

  return (
    <ToastProvider>
      <div className="app-shell">
        <a className="skip-link" href="#main">
          {t("common.skipToContent")}
        </a>
        <header className="app-header">
          <div className="app-brand">
            <span className="app-brand-mark" aria-hidden="true">
              CF
            </span>
            <span className="app-brand-name">ClientFlow</span>
            <span className="env-badge">{t("common.envBadge")}</span>
          </div>
          <span className="app-header-divider" aria-hidden="true" />
          <div className="app-workspace" aria-label={t("common.workspaceLabel")}>
            <span className="app-workspace-meta">
              <span className="app-workspace-label">{t("common.workspaceLabel")}</span>
              <strong>{tenant?.name ?? t("common.workspaceFallback")}</strong>
            </span>
            {tenant ? <span className="role-badge">{ROLE_LABELS[tenant.role]}</span> : null}
          </div>
          <div className="app-account">
            <div className="app-account-preferences">
              <ThemeToggle />
              <LanguageSwitcher />
            </div>
            <div className="app-account-user" aria-label={t("common.accountMenu")}>
              <span className="account-avatar" aria-hidden="true">
                {accountInitial(email)}
              </span>
              <span className="account-email" title={email}>
                {email}
              </span>
              <LogoutButton />
            </div>
          </div>
        </header>
        <div className="app-body">
          <AppNav permissions={permissions} pathname={pathname} />
          <main id="main" className="app-main">
            {children}
          </main>
        </div>
      </div>
    </ToastProvider>
  );
}
