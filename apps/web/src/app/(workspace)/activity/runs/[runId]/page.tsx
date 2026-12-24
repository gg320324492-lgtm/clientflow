import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { RunDetailView } from "./run-detail-view";

export const metadata: Metadata = { title: "运行详情" };

interface RunDetailPageProps {
  params: Promise<{ runId: string }>;
}

/**
 * 运行详情（CF-076）。
 *
 * 展示运行本体、步骤与每次尝试、外部操作状态及有序时间线，并提供只读的
 * 重试资格预览。页面没有任何写入型操作入口。
 */
export default async function RunDetailPage({ params }: RunDetailPageProps) {
  const { runId } = await params;

  return (
    <PageContainer width="wide" className="page-run-detail">
      <header className="page-header">
        <p className="eyebrow">
          <Link href="/activity">活动记录</Link> / 运行详情
        </p>
        <h1>运行详情</h1>
        <p className="page-summary">
          运行 <code className="run-detail-id">{runId}</code> 的步骤时间线、尝试次数、
          错误与外部副作用状态。
        </p>
      </header>

      <Suspense fallback={<LoadingState label="正在加载运行详情…" />}>
        <RunDetailView runId={runId} />
      </Suspense>
    </PageContainer>
  );
}
