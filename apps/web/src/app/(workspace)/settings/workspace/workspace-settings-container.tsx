"use client";

import { createApiClient, type ApiClient } from "@clientflow/api-client";
import { useMemo } from "react";

import { WorkspaceSettingsView } from "./workspace-settings";

export interface WorkspaceSettingsContainerProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/** 工作区设置页面容器（CF-163）。 */
export function WorkspaceSettingsContainer({
  client: injectedClient,
}: WorkspaceSettingsContainerProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  return <WorkspaceSettingsView client={injectedClient ?? defaultClient} />;
}
