import type { Metadata } from "next";
import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { FollowUpSettings } from "./follow-up-settings";

export const metadata: Metadata = { title: "跟进策略" };

/**
 * 跟进策略（CF-162，S10d 第一步）。
 *
 * 只读展示当前生效的通信策略版本与司法管辖区规则；创建/修改版本留给后续卡。
 * 租户由服务端会话派生，页面从不传递 ``tenant_id``。
 */
export default function FollowUpPolicyPage() {
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">设置</p>
        <h1>跟进策略</h1>
        <p className="page-summary">
          查看数据库时钟下当前生效的通信策略版本、发送时间窗与频次限制。没有生效版本时，发送门会阻止自动发送。
        </p>
        <p>
          <Link href="/settings">← 返回设置</Link>
        </p>
      </header>

      <FollowUpSettings />
    </PageContainer>
  );
}
