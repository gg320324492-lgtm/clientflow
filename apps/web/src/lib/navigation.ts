import type { MembershipRole } from "@clientflow/api-client";

/**
 * 导航项只包含 API 已在 ``main`` 上提供的页面。
 *
 * CF-077（集成与设置）依赖的 M6 接口已合并，因此加入「设置」入口；它的内容
 * 全部由 ``integration:read`` 保护的后端端点提供，导航也用同一权限过滤。
 * CF-075（自动化状态）仍被 CF-113 阻塞，按
 * docs/decisions/DECISION-20261207-01-m7-scope.md 不创建入口，也不创建占位页。
 */
export interface NavItem {
  href: string;
  label: string;
  description: string;
  permission: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  {
    href: "/",
    label: "总览",
    description: "事件驱动的运营指标与待关注事项",
    permission: "dashboard:read",
  },
  {
    href: "/leads",
    label: "线索收件箱",
    description: "检索、筛选与浏览线索",
    permission: "lead:read",
  },
  {
    href: "/reviews",
    label: "复核队列",
    description: "处理需要人工判断的线索",
    permission: "review:read",
  },
  {
    href: "/activity",
    label: "活动记录",
    description: "运行历史、步骤时间线与错误",
    permission: "workflow:read",
  },
  {
    href: "/settings",
    label: "设置",
    description: "CRM 与邮件连接、发件人身份与字段映射",
    permission: "integration:read",
  },
];

/** 按当前权限过滤导航项；权限列表由服务端 ``/auth/permissions`` 返回。 */
export function visibleNavItems(permissions: readonly string[]): NavItem[] {
  const granted = new Set(permissions);
  return NAV_ITEMS.filter((item) => granted.has(item.permission));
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
export const ROLE_LABELS: Record<MembershipRole, string> = {
  owner: "所有者",
  admin: "管理员",
  operator: "运营",
  viewer: "只读",
};
