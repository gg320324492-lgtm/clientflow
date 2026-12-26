"use client";

import Link from "next/link";
import type { ReactElement } from "react";

import { useI18n } from "@/components/i18n-provider";
import {
  groupedNavItems,
  isActiveNavItem,
  visibleNavItems,
  type NavGroupId,
} from "@/lib/navigation";

export interface AppNavProps {
  permissions: readonly string[];
  pathname: string;
}

/** 16px 线性图标（内联 SVG，不引入图标依赖）。 */
function NavIcon({ href }: { href: string }): ReactElement {
  const common = {
    viewBox: "0 0 24 24",
    width: 17,
    height: 17,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  switch (href) {
    case "/":
      return (
        <svg {...common}>
          <rect x="3" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="3" width="7" height="7" rx="1.5" />
          <rect x="3" y="14" width="7" height="7" rx="1.5" />
          <rect x="14" y="14" width="7" height="7" rx="1.5" />
        </svg>
      );
    case "/leads":
      return (
        <svg {...common}>
          <path d="M4 5h16v14H4z" />
          <path d="M4 7l8 6 8-6" />
        </svg>
      );
    case "/reviews":
      return (
        <svg {...common}>
          <path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z" />
          <path d="M9 12l2 2 4-4" />
        </svg>
      );
    case "/activity":
      return (
        <svg {...common}>
          <path d="M3 12h4l2.5-7 4 14 2.5-7h5" />
        </svg>
      );
    case "/automations":
      return (
        <svg {...common}>
          <path d="M13 2L4 14h7l-1 8 9-12h-7z" />
        </svg>
      );
    case "/settings":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.7 1.7 0 00.3 1.9l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.9-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.9.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.9 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.9l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.9.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.9-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.9V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="4" />
        </svg>
      );
  }
}

const GROUP_LABEL_KEYS: Record<NavGroupId, string> = {
  operations: "nav.groups.operations",
  automation: "nav.groups.automation",
  system: "nav.groups.system",
};

/** 与 apps/web/package.json 的 version 保持一致；侧栏底部低调展示（CF-209）。 */
const APP_VERSION = "1.0.0";

/**
 * 主导航。按服务端返回的权限过滤；
 * 没有权限的页面不会以灰色入口或占位页的形式出现在界面上。
 *
 * CF-207：按「运营 / 自动化 / 系统」分组，每项配线性图标与当前项强调条。
 */
export function AppNav({ permissions, pathname }: AppNavProps) {
  const groups = groupedNavItems(visibleNavItems(permissions));
  const { t } = useI18n();

  return (
    <nav className="app-nav" aria-label={t("common.mainNav")}>
      {groups.map(({ group, items }) => (
        <div className="app-nav-group" key={group}>
          <p className="app-nav-group-label">{t(GROUP_LABEL_KEYS[group])}</p>
          <ul>
            {items.map((item) => {
              const active = isActiveNavItem(item.href, pathname);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    title={item.description}
                    aria-current={active ? "page" : undefined}
                    className={active ? "app-nav-link is-active" : "app-nav-link"}
                  >
                    <span className="app-nav-icon">
                      <NavIcon href={item.href} />
                    </span>
                    <span className="app-nav-label">{item.label}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      <p className="app-nav-version">{t("common.version", { v0: APP_VERSION })}</p>
    </nav>
  );
}
