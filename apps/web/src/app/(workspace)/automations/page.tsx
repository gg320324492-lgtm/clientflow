import type { Metadata } from "next";

import { PageContainer } from "@/components/page-container";

import { AutomationsStatus } from "./automations-status";

export const metadata: Metadata = { title: "自动化状态" };

/**
 * 自动化状态（CF-075）。
 *
 * 展示预置自动化、状态、最近一次运行与安全设置。自动化暂停与紧急出站暂停是
 * 两个彼此独立的控件，分别在「预置自动化」与「紧急出站暂停」两个区块里。
 * 所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function AutomationsPage() {
  return (
    <PageContainer width="wide" className="page-automations">
      <header className="page-header">
        <p className="eyebrow">自动化</p>
        <h1>自动化状态</h1>
        <p className="page-summary">
          查看预置自动化的当前状态、活动版本与最近一次运行。暂停自动化只阻断新触发；紧急出站暂停是另一个独立的安全控件。
        </p>
      </header>

      <AutomationsStatus />
    </PageContainer>
  );
}
