import type {
  CrmMappingKind,
  EmailConnection,
  EmailProvider,
  EmailRegion,
  HighLevelConnection,
  HighLevelConnectionTestStatus,
  HighLevelHealthStatus,
  SenderVerificationStatus,
} from "@clientflow/api-client";

import type { ConnectionHealthState } from "@/components/connection-status-badge";

/*
 * 集成页的纯展示逻辑（CF-077）：状态派生、中文标签与时间格式化。
 * 这里不做任何权限判断，也不接触凭据。
 */

/**
 * GoHighLevel 连接的三态。
 *
 * 撤销即「已禁用」；只有最近一次连接测试通过（``healthy``）才算「已验证」；
 * 从未测试（``unknown``）与测试未通过（``degraded``/``failing``）都是「未验证」，
 * 具体原因在卡片里以「最近测试」一行单独说明。
 */
export function highLevelHealthState(connection: HighLevelConnection): ConnectionHealthState {
  if (connection.status === "revoked") {
    return "disabled";
  }
  return connection.health_status === "healthy" ? "verified" : "unverified";
}

/** 邮件连接的三态与后端 ``EmailConnectionStatus`` 一一对应。 */
export function emailHealthState(connection: EmailConnection): ConnectionHealthState {
  return connection.status;
}

export const HIGHLEVEL_HEALTH_LABELS: Record<HighLevelHealthStatus, string> = {
  unknown: "尚未测试",
  healthy: "健康",
  degraded: "降级",
  failing: "失败",
};

export const HIGHLEVEL_TEST_STATUS_LABELS: Record<HighLevelConnectionTestStatus, string> = {
  connected: "连接正常",
  degraded: "降级",
  failed: "失败",
};

export const EMAIL_PROVIDER_LABELS: Record<EmailProvider, string> = {
  sparkpost: "SparkPost",
  mailgun: "Mailgun",
};

export const EMAIL_REGION_LABELS: Record<EmailRegion, string> = {
  eu: "欧盟",
  us: "美国",
};

export const SENDER_VERIFICATION_LABELS: Record<SenderVerificationStatus, string> = {
  unverified: "未验证",
  verified: "已验证",
  failed: "验证失败",
};

export const CRM_MAPPING_KIND_LABELS: Record<CrmMappingKind, string> = {
  canonical: "标准",
  custom: "自定义",
};

/** 展示时间；空值显示破折号，解析失败时原样返回服务端字符串。 */
export function formatIntegrationDateTime(value: string | null): string {
  if (!value) {
    return "—";
  }
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return value;
  }
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(timestamp);
}

/** 把列表里的单条记录替换成新读模型；不存在时追加到末尾。 */
export function upsertById<T extends { id: string }>(items: readonly T[], next: T): T[] {
  const index = items.findIndex((item) => item.id === next.id);
  if (index === -1) {
    return [...items, next];
  }
  return items.map((item) => (item.id === next.id ? next : item));
}
