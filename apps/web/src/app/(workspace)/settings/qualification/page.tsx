import type { Metadata } from "next";
import Link from "next/link";

import { PageContainer } from "@/components/page-container";

import { QualificationSettings } from "./qualification-settings";

export const metadata: Metadata = { title: "资格规则" };

/**
 * 资格规则（CF-165，S10c 读取侧）。
 *
 * 只读展示代码中注册的资格路由策略版本、字段阈值与结果路由，用于解释自动
 * 路由结果。策略不在数据库里，修改需要新版本与部署；写接口留给后续卡。
 */
export default function QualificationSettingsPage() {
  return (
    <PageContainer className="page-settings">
      <header className="page-header">
        <p className="eyebrow">设置</p>
        <h1>资格规则</h1>
        <p className="page-summary">
          查看已注册的资格路由策略版本、字段置信度阈值与自动路由结果。策略由代码注册，本页只读。
        </p>
        <p>
          <Link href="/settings">← 返回设置</Link>
        </p>
      </header>

      <QualificationSettings />
    </PageContainer>
  );
}
