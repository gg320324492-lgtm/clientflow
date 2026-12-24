"use client";

import Link from "next/link";

import { useI18n } from "@/components/i18n-provider";
import { isActiveNavItem, visibleNavItems } from "@/lib/navigation";

export interface AppNavProps {
  permissions: readonly string[];
  pathname: string;
}

/**
 * 主导航。按服务端返回的权限过滤；
 * 没有权限的页面不会以灰色入口或占位页的形式出现在界面上。
 */
export function AppNav({ permissions, pathname }: AppNavProps) {
  const items = visibleNavItems(permissions);
  const { t } = useI18n();

  return (
    <nav className="app-nav" aria-label={t("common.mainNav")}>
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
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
