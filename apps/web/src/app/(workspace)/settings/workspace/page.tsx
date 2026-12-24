import type { Metadata } from "next";
import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { WorkspaceSettingsContainer } from "./workspace-settings-container";

export const metadata: Metadata = { title: "工作区设置" };

/**
 * 工作区设置（CF-163，S10a）。
 *
 * 查看工作区名称、slug、时区、语言区域与状态；Owner 可修改名称与时区。
 * 租户由服务端会话派生，页面从不传递 ``tenant_id``。
 */
export default function WorkspaceSettingsPage() {
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">设置</p>
        <h1>工作区设置</h1>
        <p className="page-summary">
          查看工作区标识、时区与状态。所有者可以修改工作区名称与时区；slug、状态与语言区域保持只读。
        </p>
        <p>
          <Link href="/settings">← 返回设置</Link>
        </p>
      </header>

      <WorkspaceSettingsContainer />
    </PageContainer>
  );
}
