"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import Link from "next/link";
import { Suspense, use } from "react";

import { LoadingState } from "@/components/async-state";
import { PageContainer } from "@/components/page-container";

import { WorkflowEditor } from "./workflow-editor";



interface WorkflowEditorPageProps {
  params: Promise<{ workflowId: string }>;
}

/**
 * 受限工作流编辑器（CF-091 卡 B）。
 *
 * 四个区域——左侧节点调色板、中间画布、右侧配置检查器、顶部版本工具栏——
 * 都在客户端渲染：所有数据请求在客户端完成，租户由服务端会话派生。
 */
export default function WorkflowEditorPage({ params }: WorkflowEditorPageProps) {
  const { t } = useI18n();
  const { workflowId } = use(params);

  return (
    <PageContainer width="xl" className="page-workflow-editor">
      <header className="page-header">
        <p className="eyebrow">
          <Link href="/automations">{t("editor.app-workspace-automations-workflowid-editor-page.2")}</Link> {t("editor.app-workspace-automations-workflowid-editor-page.3")}</p>
        <h1>{t("editor.app-workspace-automations-workflowid-editor-page.4")}</h1>
        <p className="page-summary">
          {t("editor.app-workspace-automations-workflowid-editor-page.5")}</p>
      </header>

      <Suspense fallback={<LoadingState label={t("editor.app-workspace-automations-workflowid-editor-page.6")} />}>
        <WorkflowEditor workflowId={workflowId} />
      </Suspense>
    </PageContainer>
  );
}
