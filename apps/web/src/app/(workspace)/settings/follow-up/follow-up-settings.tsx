"use client";

import { createApiClient, type ApiClient } from "@clientflow/api-client";
import { useMemo } from "react";

import { useSession } from "@/components/session-provider";

import { FollowUpPolicy } from "./follow-up-policy";

export interface FollowUpSettingsProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/** 跟进策略页面容器（CF-162 只读 + CF-164 写入）。 */
export function FollowUpSettings({ client: injectedClient }: FollowUpSettingsProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  const { permissions } = useSession();
  const canManage = permissions.includes("communication:policy_manage");
  return (
    <FollowUpPolicy
      client={injectedClient ?? defaultClient}
      canManage={canManage}
    />
  );
}
