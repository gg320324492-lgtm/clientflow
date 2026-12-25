import React from 'react';
import {AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {CLAMP, FONT, Palette, ramp} from '../theme';
import {TimelineChapter} from '../timeline';
import {interpolate} from 'remotion';

/* ------------------------------------------------------------------ */
/* 背景：底色 + 点阵 + 柔光                                             */
/* ------------------------------------------------------------------ */
export const Backdrop: React.FC<{p: Palette; glow?: boolean}> = ({p, glow = true}) => {
  return (
    <AbsoluteFill style={{background: p.bg, overflow: 'hidden'}}>
      <AbsoluteFill
        style={{
          backgroundImage: `radial-gradient(${p.dot} 1.1px, transparent 1.1px)`,
          backgroundSize: '34px 34px',
          backgroundPosition: '-6px -6px',
        }}
      />
      {glow ? (
        <>
          <div
            style={{
              position: 'absolute',
              width: 900,
              height: 900,
              borderRadius: '50%',
              left: -260,
              top: -360,
              background: p.dark
                ? 'radial-gradient(circle, rgba(255,255,255,0.07), transparent 65%)'
                : 'radial-gradient(circle, rgba(9,9,11,0.055), transparent 65%)',
            }}
          />
          <div
            style={{
              position: 'absolute',
              width: 800,
              height: 800,
              borderRadius: '50%',
              right: -240,
              bottom: -320,
              background: p.dark
                ? 'radial-gradient(circle, rgba(255,255,255,0.05), transparent 65%)'
                : 'radial-gradient(circle, rgba(9,9,11,0.04), transparent 65%)',
            }}
          />
        </>
      ) : null}
    </AbsoluteFill>
  );
};

/* ------------------------------------------------------------------ */
/* 品牌标识                                                             */
/* ------------------------------------------------------------------ */
export const BrandMark: React.FC<{size?: number; dark?: boolean; radius?: number}> = ({
  size = 56,
  dark = false,
  radius,
}) => (
  <div
    style={{
      width: size,
      height: size,
      borderRadius: radius ?? Math.round(size * 0.26),
      background: dark ? '#fafafa' : '#09090b',
      color: dark ? '#09090b' : '#fafafa',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      fontWeight: 700,
      fontSize: Math.round(size * 0.4),
      letterSpacing: -1,
      fontFamily: FONT,
      boxShadow: 'inset 0 0 0 1px rgba(255,255,255,0.08)',
      flexShrink: 0,
    }}
  >
    CF
  </div>
);

export const BrandTag: React.FC<{p: Palette; compact?: boolean}> = ({p, compact = false}) => (
  <div style={{display: 'flex', alignItems: 'center', gap: compact ? 10 : 14, color: p.ink}}>
    <BrandMark size={compact ? 30 : 34} dark={p.dark} />
    <span style={{fontSize: compact ? 22 : 24, fontWeight: 700, letterSpacing: -0.4}}>ClientFlow</span>
  </div>
);

/* ------------------------------------------------------------------ */
/* 章节外壳：背景 + 顶部章节标识 + 进出场过黑                            */
/* ------------------------------------------------------------------ */
export const ChapterShell: React.FC<{
  ch: TimelineChapter;
  p: Palette;
  children: React.ReactNode;
  chrome?: boolean;
  glow?: boolean;
  fadeIn?: number;
  fadeOut?: number;
  brand?: boolean;
}> = ({ch, p, children, chrome = true, glow = true, fadeIn = 12, fadeOut = 10, brand = true}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const opacityIn = fadeIn > 0 ? interpolate(frame, [0, fadeIn], [1, 0], CLAMP) : 0;
  const opacityOut = fadeOut > 0 ? interpolate(frame, [durationInFrames - fadeOut, durationInFrames], [0, 1], CLAMP) : 0;
  return (
    <AbsoluteFill style={{background: p.bg, color: p.ink, fontFamily: FONT}}>
      <Backdrop p={p} glow={glow} />
      {children}
      {chrome ? (
        <>
          <div
            style={{
              position: 'absolute',
              top: 46,
              left: 72,
              display: 'flex',
              alignItems: 'center',
              gap: 16,
              opacity: ramp(frame, 4, 14),
            }}
          >
            <span
              style={{
                fontSize: 22,
                fontWeight: 700,
                color: p.muted,
                fontVariantNumeric: 'tabular-nums',
                letterSpacing: 1,
              }}
            >
              {ch.index}
            </span>
            <span style={{width: 28, height: 1.5, background: p.borderStrong, display: 'inline-block'}} />
            <span style={{fontSize: 23, fontWeight: 600, color: p.muted, letterSpacing: 0.4}}>{ch.kicker}</span>
          </div>
          {brand ? (
            <div
              style={{
                position: 'absolute',
                top: 42,
                right: 72,
                opacity: ramp(frame, 4, 14) * 0.9,
              }}
            >
              <BrandTag p={p} compact />
            </div>
          ) : null}
        </>
      ) : null}
      <AbsoluteFill style={{background: '#000', opacity: opacityOut, pointerEvents: 'none'}} />
      <AbsoluteFill style={{background: '#000', opacity: opacityIn, pointerEvents: 'none'}} />
    </AbsoluteFill>
  );
};

/* ------------------------------------------------------------------ */
/* 入场动画容器                                                         */
/* ------------------------------------------------------------------ */
export const Enter: React.FC<{
  delay?: number;
  dur?: number;
  y?: number;
  x?: number;
  scale?: number;
  style?: React.CSSProperties;
  children: React.ReactNode;
}> = ({delay = 0, dur = 20, y = 26, x = 0, scale, style, children}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, dur);
  const s = scale === undefined ? 1 : interpolate(t, [0, 1], [scale, 1]);
  return (
    <div
      style={{
        opacity: t,
        transform: `translate(${(1 - t) * x}px, ${(1 - t) * y}px) scale(${s})`,
        willChange: 'transform, opacity',
        ...style,
      }}
    >
      {children}
    </div>
  );
};

/** 声明式的高亮圈 / 标注框（带脉冲） */
export const Callout: React.FC<{
  p: Palette;
  x: number;
  y: number;
  w: number;
  h: number;
  delay?: number;
  color?: string;
  label?: string;
  labelSide?: 'top' | 'bottom' | 'right' | 'left';
  radius?: number;
  pulse?: boolean;
}> = ({p, x, y, w, h, delay = 0, color, label, labelSide = 'top', radius = 16, pulse = true}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 16);
  const c = color ?? p.ink;
  const pulseAmt = pulse ? 0.5 + 0.5 * Math.sin((frame - delay) / 12) : 0;
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y,
        width: w,
        height: h,
        borderRadius: radius,
        border: `3px solid ${c}`,
        opacity: t,
        transform: `scale(${interpolate(t, [0, 1], [1.06, 1])})`,
        boxShadow: `0 0 0 ${4 + pulseAmt * 5}px ${c === p.ink ? (p.dark ? 'rgba(250,250,250,0.12)' : 'rgba(9,9,11,0.08)') : 'rgba(24,24,27,0.08)'}`,
        pointerEvents: 'none',
      }}
    >
      {label ? (
        <div
          style={{
            position: 'absolute',
            ...(labelSide === 'top'
              ? {top: -38, left: 8}
              : labelSide === 'bottom'
                ? {bottom: -38, left: 8}
                : labelSide === 'right'
                  ? {left: w + 12, top: '50%', transform: 'translateY(-50%)'}
                  : {right: w + 12, top: '50%', transform: 'translateY(-50%)'}),
            whiteSpace: 'nowrap',
            background: c,
            color: p.dark ? '#09090b' : '#fafafa',
            fontSize: 20,
            fontWeight: 600,
            padding: '6px 12px',
            borderRadius: 8,
            boxShadow: p.shadow,
          }}
        >
          {label}
        </div>
      ) : null}
    </div>
  );
};

/* ------------------------------------------------------------------ */
/* 真实界面截图                                                         */
/* ------------------------------------------------------------------ */
export const SHOTS: Record<string, [number, number]> = {
  '01-login': [1440, 964],
  '01c-login-en': [1440, 964],
  '02-overview': [1440, 900],
  '02d-shell-command-palette': [1440, 900],
  '02e-shell-theme-dark': [1440, 900],
  '03-leads': [1440, 900],
  '03b-leads-select-open': [1440, 900],
  '03c-leads-datepicker-open': [1440, 900],
  '03d-leads-bulk-bar': [1440, 900],
  '04-lead-detail': [1440, 1922],
  '04b-lead-assignee-select': [1440, 900],
  '05-reviews': [1440, 900],
  '06-activity': [1440, 900],
  '06b-activity-select-open': [1440, 900],
  '07-run-detail': [1440, 2255],
  '07b-run-step-output': [1440, 900],
  '07c-run-retry-preview': [1440, 900],
  '08-automations': [1440, 1049],
  '08b-automations-pause-confirm': [1440, 900],
  '08c-automations-emergency-pause-confirm': [1440, 900],
  '08d-automations-dark': [1440, 900],
  '09-editor': [1440, 1341],
  '09b-editor-version-history': [1440, 900],
  '10-1-settings-integrations': [1440, 2609],
  '10-1b-settings-crm-create-form': [1440, 900],
  '10-1c-settings-webhook-deliveries': [1440, 900],
  '10-2-settings-team': [1440, 900],
  '10-3-settings-follow-up': [1440, 1158],
  '10-4-settings-qualification': [1440, 966],
  '10-5-settings-workspace': [1440, 1322],
};

export type Crop = {x: number; y: number; w: number; h?: number};

export const Shot: React.FC<{
  name: keyof typeof SHOTS | string;
  width: number;
  height: number;
  crop?: Crop;
  radius?: number;
  border?: boolean;
  shadow?: boolean;
  style?: React.CSSProperties;
  imgStyle?: React.CSSProperties;
  p?: Palette;
}> = ({name, width, height, crop, radius = 18, border = true, shadow = true, style, imgStyle, p}) => {
  const [imgW, imgH] = SHOTS[name] ?? [1440, 900];
  const scale = crop ? width / crop.w : width / imgW;
  const left = crop ? -crop.x * scale : 0;
  const top = crop ? -crop.y * scale : 0;
  return (
    <div
      style={{
        width,
        height,
        position: 'relative',
        overflow: 'hidden',
        borderRadius: radius,
        border: border ? `1px solid ${p ? p.border : 'rgba(9,9,11,0.12)'}` : 'none',
        boxShadow: shadow ? (p ? p.shadow : '0 30px 70px -24px rgba(9,9,11,0.3), 0 8px 22px -12px rgba(9,9,11,0.18)') : 'none',
        background: '#fff',
        flexShrink: 0,
        ...style,
      }}
    >
      <Img
        src={staticFile(`shots/${name}.jpg`)}
        style={{
          position: 'absolute',
          left,
          top,
          width: imgW * scale,
          height: imgH * scale,
          maxWidth: 'none',
          ...imgStyle,
        }}
      />
    </div>
  );
};

/** 带浏览器外框的截图（圆角 + 地址栏） */
export const BrowserShot: React.FC<{
  name: string;
  width: number;
  height: number;
  crop?: Crop;
  url?: string;
  p: Palette;
  chrome?: boolean;
  style?: React.CSSProperties;
  radius?: number;
}> = ({name, width, height, crop, url = 'localhost:3000', p, chrome = true, style, radius = 22}) => {
  const bar = chrome ? 46 : 0;
  return (
    <div
      style={{
        width,
        height,
        borderRadius: radius,
        overflow: 'hidden',
        background: p.dark ? '#18181b' : '#ffffff',
        border: `1px solid ${p.dark ? 'rgba(250,250,250,0.14)' : 'rgba(9,9,11,0.12)'}`,
        boxShadow: p.shadow,
        flexShrink: 0,
        ...style,
      }}
    >
      {chrome ? (
        <div
          style={{
            height: bar,
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            padding: '0 18px',
            background: p.dark ? '#1c1c20' : '#f4f4f5',
            borderBottom: `1px solid ${p.border}`,
          }}
        >
          <span style={{width: 11, height: 11, borderRadius: 99, background: '#ff5f57', display: 'inline-block'}} />
          <span style={{width: 11, height: 11, borderRadius: 99, background: '#febc2e', display: 'inline-block'}} />
          <span style={{width: 11, height: 11, borderRadius: 99, background: '#28c840', display: 'inline-block'}} />
          <div
            style={{
              margin: '0 auto',
              fontSize: 17,
              color: p.muted,
              background: p.dark ? '#101012' : '#ffffff',
              border: `1px solid ${p.border}`,
              borderRadius: 8,
              padding: '3px 18px',
              fontWeight: 500,
              display: 'flex',
              alignItems: 'center',
              gap: 8,
            }}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
              <rect x="4" y="11" width="16" height="10" rx="2" />
              <path d="M8 11V7a4 4 0 0 1 8 0v4" />
            </svg>
            {url}
          </div>
          <span style={{width: 58}} />
        </div>
      ) : null}
      <Shot
        name={name}
        width={width}
        height={height - bar}
        crop={crop}
        radius={0}
        border={false}
        shadow={false}
        p={p}
      />
    </div>
  );
};

/* ------------------------------------------------------------------ */
/* 小标签 / 状态点                                                      */
/* ------------------------------------------------------------------ */
export const Pill: React.FC<{
  p: Palette;
  children: React.ReactNode;
  tone?: 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'solid';
  size?: number;
  icon?: React.ReactNode;
  style?: React.CSSProperties;
}> = ({p, children, tone = 'neutral', size = 22, icon, style}) => {
  const tones: Record<string, {bg: string; fg: string; bd: string}> = p.dark
    ? {
        neutral: {bg: 'rgba(250,250,250,0.06)', fg: p.ink2, bd: 'rgba(250,250,250,0.14)'},
        good: {bg: 'rgba(74,222,128,0.12)', fg: p.good, bd: 'rgba(74,222,128,0.3)'},
        warn: {bg: 'rgba(251,191,36,0.12)', fg: p.warn, bd: 'rgba(251,191,36,0.3)'},
        bad: {bg: 'rgba(251,113,133,0.12)', fg: p.bad, bd: 'rgba(251,113,133,0.3)'},
        info: {bg: 'rgba(96,165,250,0.12)', fg: p.info, bd: 'rgba(96,165,250,0.3)'},
        solid: {bg: '#fafafa', fg: '#09090b', bd: '#fafafa'},
      }
    : {
        neutral: {bg: '#f4f4f5', fg: '#3f3f46', bd: '#e4e4e7'},
        good: {bg: '#f0fdf4', fg: p.good, bd: '#bbf7d0'},
        warn: {bg: '#fffbeb', fg: p.warn, bd: '#fde68a'},
        bad: {bg: '#fff1f2', fg: p.bad, bd: '#fecdd3'},
        info: {bg: '#eff6ff', fg: p.info, bd: '#bfdbfe'},
        solid: {bg: '#18181b', fg: '#ffffff', bd: '#18181b'},
      };
  const t = tones[tone];
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 8,
        background: t.bg,
        color: t.fg,
        border: `1px solid ${t.bd}`,
        borderRadius: 999,
        padding: `${Math.round(size * 0.28)}px ${Math.round(size * 0.7)}px`,
        fontSize: size,
        fontWeight: 600,
        lineHeight: 1.1,
        whiteSpace: 'nowrap',
        ...style,
      }}
    >
      {icon}
      {children}
    </span>
  );
};

/** 极简图标：圆点 / 对勾 / 叉 / 锁 / 盾 */
export const IconCheck: React.FC<{size?: number; color?: string; stroke?: number}> = ({size = 22, color = 'currentColor', stroke = 2.6}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round">
    <path d="M20 6 9 17l-5-5" />
  </svg>
);
export const IconX: React.FC<{size?: number; color?: string}> = ({size = 22, color = 'currentColor'}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.6" strokeLinecap="round">
    <path d="M18 6 6 18M6 6l12 12" />
  </svg>
);
export const IconLock: React.FC<{size?: number; color?: string}> = ({size = 22, color = 'currentColor'}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="4" y="11" width="16" height="10" rx="2" />
    <path d="M8 11V7a4 4 0 0 1 8 0v4" />
  </svg>
);
export const IconShield: React.FC<{size?: number; color?: string; stroke?: number}> = ({size = 22, color = 'currentColor', stroke = 2.2}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 3 4.5 6v6c0 4.4 3.1 7.9 7.5 9 4.4-1.1 7.5-4.6 7.5-9V6L12 3Z" />
    <path d="m9 12 2.2 2.2L15.5 10" />
  </svg>
);
export const IconArrow: React.FC<{size?: number; color?: string; stroke?: number}> = ({size = 22, color = 'currentColor', stroke = 2.2}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);
export const IconMail: React.FC<{size?: number; color?: string}> = ({size = 22, color = 'currentColor'}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <path d="m3 7 9 6 9-6" />
  </svg>
);
export const IconClock: React.FC<{size?: number; color?: string}> = ({size = 22, color = 'currentColor'}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);
export const IconUser: React.FC<{size?: number; color?: string}> = ({size = 22, color = 'currentColor'}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </svg>
);
export const IconSpark: React.FC<{size?: number; color?: string}> = ({size = 22, color = 'currentColor'}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18" />
    <circle cx="12" cy="12" r="2.4" />
  </svg>
);

/** 章节主标题（大标题 + 副标题） */
export const Heading: React.FC<{
  p: Palette;
  title: string;
  sub?: string;
  delay?: number;
  size?: number;
  style?: React.CSSProperties;
}> = ({p, title, sub, delay = 0, size = 62, style}) => (
  <Enter delay={delay} y={22}>
    <div style={style}>
      <div style={{fontSize: size, fontWeight: 700, letterSpacing: -1.6, color: p.ink, lineHeight: 1.12}}>{title}</div>
      {sub ? <div style={{fontSize: Math.round(size * 0.4), color: p.muted, marginTop: 14, fontWeight: 500}}>{sub}</div> : null}
    </div>
  </Enter>
);

/** 底部安全区提示：字幕占据 y≈940–1040，关键画面放在 0–920 */
export const SAFE_BOTTOM = 930;
