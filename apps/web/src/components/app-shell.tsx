"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { AppNav } from "@/components/app-nav";
import { useI18n } from "@/components/i18n-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { LogoutButton } from "@/components/logout-button";
import { useSession } from "@/components/session-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { ToastProvider } from "@/components/toast-provider";
import { CommandPalette } from "@/components/ui/command-palette";
import { Tooltip } from "@/components/ui/tooltip";
import { ROLE_LABELS } from "@/lib/navigation";
import { interpolate } from "@/lib/i18n/translate";

export interface AppShellProps {
  children: ReactNode;
}

/** 账号头像首字母。 */
function accountInitial(email: string | undefined): string {
  const trimmed = email?.trim() ?? "";
  return trimmed ? trimmed[0]!.toUpperCase() : "?";
}

/** 登录后的应用外壳（CF-213）：左侧边栏 + 顶栏 + 内容区。 */
export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const { user, tenant, permissions } = useSession();
  const { t } = useI18n();
  const email = user?.email;
  const [paletteOpen, setPaletteOpen] = useState(false);
  // 订阅平台信息：macOS 展示 ⌘K，其余平台展示 Ctrl K（服务端默认 Ctrl K）。
  const isMac = useSyncExternalStore(
    () => () => undefined,
    () => /Mac|iPhone|iPad/.test(navigator.platform),
    () => false,
  );
  const shortcutKey = isMac ? "⌘K" : "Ctrl K";

  // ⌘K / Ctrl+K 打开命令面板。
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <ToastProvider>
      <div className="app-shell">
        <a className="skip-link" href="#main">
          {t("common.skipToContent")}
        </a>
        <div className="app-body">
          <aside className="app-sidebar">
            <div className="app-brand">
              <span className="app-brand-mark" aria-hidden="true">
                CF
              </span>
              <span className="app-brand-name">ClientFlow</span>
              <span className="env-badge">{t("common.envBadge")}</span>
            </div>

            <div className="app-workspace" aria-label={t("common.workspaceLabel")}>
              <span className="app-workspace-label">{t("common.workspaceLabel")}</span>
              <span className="app-workspace-line">
                <strong>{tenant?.name ?? t("common.workspaceFallback")}</strong>
                {tenant ? <span className="role-badge">{ROLE_LABELS[tenant.role]}</span> : null}
              </span>
            </div>

            <AppNav permissions={permissions} pathname={pathname ?? "/"} />

            <div className="app-sidebar-foot">
              <div className="account-card">
                <span className="account-avatar" aria-hidden="true">
                  {accountInitial(email)}
                </span>
                <span className="account-meta">
                  <span className="account-email" title={email}>
                    {email ?? "—"}
                  </span>
                  <span className="account-role">{t("common.shell.workspaceOwner")}</span>
                </span>
              </div>
              <LogoutButton />
            </div>
          </aside>

          <div className="app-column">
            <header className="app-header">
              <button
                type="button"
                className="app-search"
                aria-label={t("common.shell.search")}
                aria-haspopup="dialog"
                aria-expanded={paletteOpen}
                onClick={() => setPaletteOpen(true)}
              >
                <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                  <circle cx="11" cy="11" r="7" />
                  <path d="M20 20l-3.5-3.5" />
                </svg>
                <span className="app-search-label">{t("common.shell.search")}</span>
                <kbd className="app-search-kbd">{shortcutKey}</kbd>
              </button>

              <div className="app-header-actions">
                <Tooltip content={t("common.shell.notificationsEmpty")} placement="bottom">
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={t("common.shell.notifications")}
                  >
                    <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M18 8a6 6 0 10-12 0c0 7-3 8-3 8h18s-3-1-3-8" />
                      <path d="M13.7 20a2 2 0 01-3.4 0" />
                    </svg>
                  </button>
                </Tooltip>
                <ThemeToggle />
                <LanguageSwitcher />
                <Tooltip
                  content={interpolate(t("common.shell.helpBody"), { key: shortcutKey })}
                  placement="bottom"
                >
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={t("common.shell.help")}
                  >
                    <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <circle cx="12" cy="12" r="9" />
                      <path d="M9.5 9.5a2.5 2.5 0 114 2c-.9.6-1.5 1.1-1.5 2.2" />
                      <circle cx="12" cy="17" r=".6" fill="currentColor" />
                    </svg>
                  </button>
                </Tooltip>
              </div>
            </header>

            <main id="main" className="app-main">
              {children}
            </main>
          </div>
        </div>

        <CommandPalette
          open={paletteOpen}
          permissions={permissions}
          onClose={() => setPaletteOpen(false)}
        />
      </div>
    </ToastProvider>
  );
}
