import type { Metadata } from "next";
import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { IntegrationsSettings } from "./integrations-settings";

export const metadata: Metadata = { title: "集成与设置" };

/**
 * 集成与设置（CF-077）。
 *
 * CRM 连接、邮件连接与发件人、CRM 字段映射三块。所有数据请求在客户端完成，
 * 租户由服务端会话派生；凭据保存后永不显示。
 */
export default function SettingsPage() {
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">设置</p>
        <h1>集成与设置</h1>
        <p className="page-summary">
          查看 CRM 与邮件连接的健康状态。管理员可以创建、轮换、撤销与测试连接，并登记发件人身份；凭据保存后永不显示。
        </p>
      </header>

      <nav className="settings-links" aria-label="设置分区">
        <Link href="/settings/team" className="settings-link-card">
          <strong>团队与角色</strong>
          <span>查看工作区成员，调整角色或暂停/恢复访问。</span>
        </Link>
        <Link href="/settings/follow-up" className="settings-link-card">
          <strong>跟进策略</strong>
          <span>查看当前生效的通信策略、发送时间窗与频次限制。</span>
        </Link>
        <Link href="/settings/qualification" className="settings-link-card">
          <strong>资格规则</strong>
          <span>查看已注册的资格策略版本、字段阈值与自动路由结果。</span>
        </Link>
        <Link href="/settings/workspace" className="settings-link-card">
          <strong>工作区设置</strong>
          <span>查看工作区标识与状态，所有者可修改名称与时区。</span>
        </Link>
      </nav>

      <IntegrationsSettings />
    </PageContainer>
  );
}
