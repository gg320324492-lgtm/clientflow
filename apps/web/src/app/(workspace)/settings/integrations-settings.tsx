"use client";

import { createApiClient, type ApiClient } from "@clientflow/api-client";
import { useMemo } from "react";

import { ConnectionHealthLegend } from "@/components/connection-status-badge";
import { useSession } from "@/components/session-provider";

import { CrmConnectionsSection } from "./crm-connections-section";
import { EmailConnectionsSection } from "./email-connections-section";
import { FieldMappingsSection } from "./field-mappings-section";
import { WebhookEndpointsSection } from "./webhook-endpoints-section";

export interface IntegrationsSettingsProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 集成与设置（CF-077）。
 *
 * 三个区块各自加载、各自呈现加载/空/错误状态：某一块失败不会连累其他块。
 * 权限列表只用来决定是否显示写操作入口（体验优化）；真正的拒绝由服务端 403
 * 决定，页面会把它渲染成中文提示。
 */
export function IntegrationsSettings({ client: injectedClient }: IntegrationsSettingsProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const canManage = permissions.includes("integration:manage");

  return (
    <div className="integrations-settings">
      <ConnectionHealthLegend />
      {canManage ? null : (
        <p className="integration-readonly-banner">
          当前角色为只读：可以查看连接健康状态，不能创建、轮换、撤销或测试连接。
        </p>
      )}
      <CrmConnectionsSection client={client} canManage={canManage} />
      <EmailConnectionsSection client={client} canManage={canManage} />
      <WebhookEndpointsSection client={client} canManage={canManage} />
      <FieldMappingsSection client={client} />
    </div>
  );
}
