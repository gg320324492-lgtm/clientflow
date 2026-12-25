import type { ReactElement, SVGProps } from "react";

/**
 * 空状态模块图标（CF-209）。
 *
 * 与导航、EmptyState 默认图标保持同一套线性风格（22px、1.7 描边、圆角端点），
 * 所有图标标记 aria-hidden，由 EmptyState 标题承担语义。
 */

function SvgIcon({
  children,
  ...rest
}: SVGProps<SVGSVGElement> & { children: ReactElement | ReactElement[] }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="22"
      height="22"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  );
}

/** CRM：插头。 */
export function PlugIcon() {
  return (
    <SvgIcon>
      <path d="M9 3v5M15 3v5" />
      <path d="M6 8h12v3a6 6 0 01-12 0z" />
      <path d="M12 17v4" />
    </SvgIcon>
  );
}

/** 邮件：信封。 */
export function EnvelopeIcon() {
  return (
    <SvgIcon>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 7l9 6 9-6" />
    </SvgIcon>
  );
}

/** Webhook：链接。 */
export function LinkIcon() {
  return (
    <SvgIcon>
      <path d="M10 13a5 5 0 007 0l3-3a5 5 0 00-7-7l-1 1" />
      <path d="M14 11a5 5 0 00-7 0l-3 3a5 5 0 007 7l1-1" />
    </SvgIcon>
  );
}

/** 复核队列：剪贴板。 */
export function ClipboardIcon() {
  return (
    <SvgIcon>
      <rect x="5" y="4" width="14" height="17" rx="2" />
      <path d="M9 4V3h6v1" />
      <path d="M9 10h6M9 14h6M9 18h4" />
    </SvgIcon>
  );
}

/** 跟进策略：时钟。 */
export function ClockIcon() {
  return (
    <SvgIcon>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </SvgIcon>
  );
}

/** 团队：用户。 */
export function UsersIcon() {
  return (
    <SvgIcon>
      <circle cx="9" cy="8" r="3.5" />
      <path d="M3 20a6 6 0 0112 0" />
      <path d="M16 4.5a3.5 3.5 0 010 7" />
      <path d="M18 13.5a6 6 0 013 5.5" />
    </SvgIcon>
  );
}

/** 活动记录：脉冲。 */
export function ActivityIcon() {
  return (
    <SvgIcon>
      <path d="M3 12h4l2.5-7 4 14 2.5-7h5" />
    </SvgIcon>
  );
}

/** 自动化：闪电。 */
export function BoltIcon() {
  return (
    <SvgIcon>
      <path d="M13 2L4 14h7l-1 8 9-12h-7z" />
    </SvgIcon>
  );
}

/** 线索收件箱：收件箱。 */
export function InboxIcon() {
  return (
    <SvgIcon>
      <path d="M4 13l2.5-8h11L20 13" />
      <path d="M4 13v6h16v-6h-5l-1.5 2.5h-3L9 13z" />
    </SvgIcon>
  );
}
