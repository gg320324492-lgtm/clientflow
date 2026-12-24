import type { Metadata } from "next";
import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { TeamSettings } from "./team-settings";

export const metadata: Metadata = { title: "团队与角色" };

/**
 * 团队与角色（CF-158，S10b）。
 *
 * 查看当前工作区成员并调整角色/状态；邀请与所有权转移不在本页范围内。
 * 租户由服务端会话派生，页面从不传递 ``tenant_id``。
 */
export default function TeamPage() {
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">设置</p>
        <h1>团队与角色</h1>
        <p className="page-summary">
          查看工作区成员，并为非所有者成员调整角色或暂停/恢复访问。所有者角色只能通过所有权转移更改；任何人都不能修改自己的成员关系。
        </p>
        <p>
          <Link href="/settings">← 返回设置</Link>
        </p>
      </header>

      <TeamSettings />
    </PageContainer>
  );
}
