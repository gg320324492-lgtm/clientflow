"use client";

import { createApiClient, type ApiClient } from "@clientflow/api-client";
import { useMemo } from "react";

import { TeamSection } from "./team-section";

export interface TeamSettingsProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/** 团队与角色页面容器（CF-158）。 */
export function TeamSettings({ client: injectedClient }: TeamSettingsProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  return <TeamSection client={injectedClient ?? defaultClient} />;
}
