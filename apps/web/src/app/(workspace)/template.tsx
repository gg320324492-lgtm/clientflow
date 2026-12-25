import type { ReactNode } from "react";

/**
 * 工作区页面切换包装（CF-210）。
 *
 * 仅提供一个淡入容器，不改变布局盒模型；实际动效由 CSS 令牌控制，
 * 并在 prefers-reduced-motion 下关闭。
 */
export default function WorkspaceTemplate({ children }: { children: ReactNode }) {
  return <div className="page-enter">{children}</div>;
}
