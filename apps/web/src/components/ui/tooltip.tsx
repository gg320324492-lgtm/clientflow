"use client";

import {
  cloneElement,
  useId,
  type ReactElement,
  type ReactNode,
} from "react";

export interface TooltipProps {
  /** 提示文案；为空时不渲染气泡。 */
  content: ReactNode;
  /** 触发元素：单个可聚焦元素（按钮等）。 */
  children: ReactElement<{ "aria-describedby"?: string }>;
  placement?: "top" | "bottom";
}

/**
 * 轻量提示气泡（CF-213）：悬停或键盘聚焦触发元素时显示，role="tooltip"，
 * 并通过 aria-describedby 与触发元素关联。纯 CSS 显隐，无需额外依赖。
 */
export function Tooltip({ content, children, placement = "top" }: TooltipProps) {
  const id = useId();
  if (content === null || content === undefined || content === "") {
    return children;
  }
  const trigger = cloneElement(children, {
    "aria-describedby": [children.props["aria-describedby"], id].filter(Boolean).join(" "),
  });
  return (
    <span className={`ui-tooltip ui-tooltip-${placement}`}>
      {trigger}
      <span role="tooltip" id={id} className="ui-tooltip-content">
        {content}
      </span>
    </span>
  );
}
