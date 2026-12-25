import type { MembershipRole } from "@clientflow/api-client";

import { tr } from "@/lib/i18n/translate";

/**
 * 导航项只包含 API 已在 ``main`` 上提供的页面。
 *
 * CF-077（集成与设置）的内容全部由 ``integration:read`` 保护的后端端点提供，
 * 导航也用同一权限过滤。CF-075（自动化状态）依赖的 CF-113 已合并，因此加入
 * 「自动化」入口；它的列表、详情与最近一次运行都由 ``workflow:read`` 保护，
 * 导航用同一权限过滤。写操作（自动化暂停 ``workflow:manage``、紧急出站暂停
 * ``settings:manage``）不是导航权限，页面内各自判断。
 */
/** CF-207：侧边栏按工作流阶段分组呈现。 */
export type NavGroupId = "operations" | "automation" | "system";

export const NAV_GROUPS: readonly NavGroupId[] = ["operations", "automation", "system"];

export interface NavItem {
  href: string;
  label: string;
  description: string;
  permission: string;
  group: NavGroupId;
}

export const NAV_ITEMS: readonly NavItem[] = [
  {
    href: "/",
    group: "operations",
    get label() {
      return tr("nav.home.label");
    },
    get description() {
      return tr("nav.home.description");
    },
    permission: "dashboard:read",
  },
  {
    href: "/leads",
    group: "operations",
    get label() {
      return tr("nav.leads.label");
    },
    get description() {
      return tr("nav.leads.description");
    },
    permission: "lead:read",
  },
  {
    href: "/reviews",
    group: "operations",
    get label() {
      return tr("nav.reviews.label");
    },
    get description() {
      return tr("nav.reviews.description");
    },
    permission: "review:read",
  },
  {
    href: "/activity",
    group: "automation",
    get label() {
      return tr("nav.activity.label");
    },
    get description() {
      return tr("nav.activity.description");
    },
    permission: "workflow:read",
  },
  {
    href: "/automations",
    group: "automation",
    get label() {
      return tr("nav.automations.label");
    },
    get description() {
      return tr("nav.automations.description");
    },
    permission: "workflow:read",
  },
  {
    href: "/settings",
    group: "system",
    get label() {
      return tr("nav.settings.label");
    },
    get description() {
      return tr("nav.settings.description");
    },
    permission: "integration:read",
  },
];

/** 按当前权限过滤导航项；权限列表由服务端 ``/auth/permissions`` 返回。 */
export function visibleNavItems(permissions: readonly string[]): NavItem[] {
  const granted = new Set(permissions);
  return NAV_ITEMS.filter((item) => granted.has(item.permission));
}

/** 把可见导航项按分组归并；空分组不返回，保持既有顺序。 */
export function groupedNavItems(
  items: readonly NavItem[],
): { group: NavGroupId; items: NavItem[] }[] {
  return NAV_GROUPS.map((group) => ({
    group,
    items: items.filter((item) => item.group === group),
  })).filter((entry) => entry.items.length > 0);
}

/** 判断导航项是否处于激活状态（含子路由）。 */
export function isActiveNavItem(href: string, pathname: string): boolean {
  if (href === "/") {
    return pathname === "/";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** 线索详情不占导航项，由收件箱行进入。 */
export function leadDetailHref(leadId: string): string {
  return `/leads/${encodeURIComponent(leadId)}`;
}

/** 角色中文标签，仅用于界面展示；权限判断始终以服务端权限列表为准。 */
export const ROLE_LABELS: Readonly<Record<MembershipRole, string>> = {
  get owner() {
    return tr("nav.roles.owner");
  },
  get admin() {
    return tr("nav.roles.admin");
  },
  get operator() {
    return tr("nav.roles.operator");
  },
  get viewer() {
    return tr("nav.roles.viewer");
  },
};
