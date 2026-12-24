import type { ReactNode } from "react";

/** 页面内容宽度档位，对应 globals.css 里的 --page-max-width-*。 */
export type PageContainerWidth = "default" | "wide" | "xl";

export interface PageContainerProps {
  children: ReactNode;
  /** 内容最大宽度档位；页面只选档位，不各自硬编码宽度。 */
  width?: PageContainerWidth;
  /** 页面级样式钩子（例如 page-overview）；不要用在这里设置宽度。 */
  className?: string;
}

const WIDTH_CLASS: Record<PageContainerWidth, string> = {
  default: "page-container-default",
  wide: "page-container-wide",
  xl: "page-container-xl",
};

/**
 * 统一页面容器（CF-199）。
 *
 * 主区里的每个页面都包在居中容器内（margin-inline: auto），宽屏下左右留白对称，
 * 窄屏下随可用宽度收缩。宽度只由档位决定，避免每页各自写 max-width。
 */
export function PageContainer({
  children,
  width = "default",
  className,
}: PageContainerProps) {
  const classes = ["page", "page-container", WIDTH_CLASS[width], className]
    .filter(Boolean)
    .join(" ");

  return <section className={classes}>{children}</section>;
}
