import type { Metadata } from "next";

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
    <section className="page page-settings">
      <header className="page-header">
        <p className="eyebrow">设置</p>
        <h1>集成与设置</h1>
        <p className="page-summary">
          查看 CRM 与邮件连接的健康状态。管理员可以创建、轮换、撤销与测试连接，并登记发件人身份；凭据保存后永不显示。
        </p>
      </header>

      <IntegrationsSettings />
    </section>
  );
}
