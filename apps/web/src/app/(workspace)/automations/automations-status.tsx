"use client";

import { createApiClient, type ApiClient } from "@clientflow/api-client";
import { useMemo } from "react";

import { useSession } from "@/components/session-provider";

import { AutomationListSection } from "./automation-list-section";
import { EmergencyPauseSection } from "./emergency-pause-section";

export interface AutomationsStatusProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 自动化状态（CF-075）。
 *
 * 两个彼此独立的区块，对应 ADR-015 的两个控件：
 *
 * - 预置自动化：单条定义的暂停/恢复，需要 ``workflow:manage``；
 * - 紧急出站暂停：工作区级的出站闸门，需要 ``settings:manage``（Owner/Admin）。
 *
 * 它们各有自己的数据来源、自己的写操作与自己的错误提示；权限列表只用来决定
 * 是否显示写按钮，真正的拒绝由服务端 403 决定并如实渲染。
 */
export function AutomationsStatus({ client: injectedClient }: AutomationsStatusProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const canManageAutomations = permissions.includes("workflow:manage");
  const canManageOutboundPause = permissions.includes("settings:manage");

  return (
    <div className="automations-status">
      <AutomationListSection client={client} canManage={canManageAutomations} />
      <EmergencyPauseSection client={client} canManage={canManageOutboundPause} />
    </div>
  );
}
