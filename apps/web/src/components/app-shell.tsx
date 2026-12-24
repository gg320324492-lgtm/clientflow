"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { AppNav } from "@/components/app-nav";
import { useI18n } from "@/components/i18n-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { LogoutButton } from "@/components/logout-button";
import { useSession } from "@/components/session-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { ROLE_LABELS } from "@/lib/navigation";

export interface AppShellProps {
  children: ReactNode;
}

/** 登录后的应用外壳：顶栏工作区上下文 + 主导航 + 内容区。 */
export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const { user, tenant, permissions } = useSession();
  const { t } = useI18n();

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="app-brand">
          <span className="app-brand-name">ClientFlow</span>
          <span className="env-badge">{t("common.envBadge")}</span>
        </div>
        <div className="app-workspace" aria-label={t("common.workspaceLabel")}>
          <strong>{tenant?.name ?? t("common.workspaceFallback")}</strong>
          {tenant ? <span className="role-badge">{ROLE_LABELS[tenant.role]}</span> : null}
        </div>
        <div className="app-account">
          <ThemeToggle />
          <LanguageSwitcher />
          <span className="account-email">{user?.email}</span>
          <LogoutButton />
        </div>
      </header>
      <div className="app-body">
        <AppNav permissions={permissions} pathname={pathname} />
        <main id="main" className="app-main">
          {children}
        </main>
      </div>
    </div>
  );
}
