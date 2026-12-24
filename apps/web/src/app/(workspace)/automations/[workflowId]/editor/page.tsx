import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { WorkflowEditor } from "./workflow-editor";

export const metadata: Metadata = { title: "工作流编辑器" };

interface WorkflowEditorPageProps {
  params: Promise<{ workflowId: string }>;
}

/**
 * 受限工作流编辑器（CF-091 卡 B）。
 *
 * 四个区域——左侧节点调色板、中间画布、右侧配置检查器、顶部版本工具栏——
 * 都在客户端渲染：所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default async function WorkflowEditorPage({ params }: WorkflowEditorPageProps) {
  const { workflowId } = await params;

  return (
    <PageContainer width="xl" className="page-workflow-editor">
      <header className="page-header">
        <p className="eyebrow">
          <Link href="/automations">自动化</Link> / 工作流编辑器
        </p>
        <h1>工作流编辑器</h1>
        <p className="page-summary">
          只能使用注册表批准的节点类型。草稿可以反复保存，保存不会新增版本；已发布的版本不可修改。
        </p>
      </header>

      <Suspense fallback={<LoadingState label="正在加载工作流编辑器…" />}>
        <WorkflowEditor workflowId={workflowId} />
      </Suspense>
    </PageContainer>
  );
}
