"use client";

import { createApiClient, type ApiClient } from "@clientflow/api-client";
import { useMemo } from "react";

import { FollowUpPolicy } from "./follow-up-policy";

export interface FollowUpSettingsProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/** 跟进策略页面容器（CF-162）。 */
export function FollowUpSettings({ client: injectedClient }: FollowUpSettingsProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  return <FollowUpPolicy client={injectedClient ?? defaultClient} />;
}
