import {Easing, interpolate, spring} from 'remotion';

export const FONT = "'Inter', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', sans-serif";

export type Palette = {
  dark: boolean;
  bg: string;
  bg2: string;
  card: string;
  card2: string;
  ink: string;
  ink2: string;
  muted: string;
  faint: string;
  border: string;
  borderStrong: string;
  accent: string;
  accentInk: string;
  good: string;
  warn: string;
  bad: string;
  info: string;
  dot: string;
  shadow: string;
};

export const LIGHT: Palette = {
  dark: false,
  bg: '#f4f4f5',
  bg2: '#ececee',
  card: '#ffffff',
  card2: '#fafafa',
  ink: '#09090b',
  ink2: '#27272a',
  muted: '#71717a',
  faint: '#a1a1aa',
  border: '#e4e4e7',
  borderStrong: '#d4d4d8',
  accent: '#18181b',
  accentInk: '#ffffff',
  good: '#15803d',
  warn: '#b45309',
  bad: '#be123c',
  info: '#1d4ed8',
  dot: 'rgba(9,9,11,0.085)',
  shadow: '0 30px 70px -24px rgba(9,9,11,0.28), 0 8px 22px -12px rgba(9,9,11,0.18)',
};

export const DARK: Palette = {
  dark: true,
  bg: '#09090b',
  bg2: '#101012',
  card: '#141416',
  card2: '#1b1b1f',
  ink: '#fafafa',
  ink2: '#e4e4e7',
  muted: '#a1a1aa',
  faint: '#71717a',
  border: '#27272a',
  borderStrong: '#3f3f46',
  accent: '#fafafa',
  accentInk: '#09090b',
  good: '#4ade80',
  warn: '#fbbf24',
  bad: '#fb7185',
  info: '#60a5fa',
  dot: 'rgba(250,250,250,0.08)',
  shadow: '0 40px 90px -30px rgba(0,0,0,0.85), 0 10px 30px -14px rgba(0,0,0,0.7)',
};

export const CLAMP = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
export const EASE_OUT = Easing.bezier(0.22, 1, 0.36, 1);
export const EASE_IN_OUT = Easing.bezier(0.65, 0, 0.35, 1);

/** 0→1 的缓动进度（带缓出） */
export const ramp = (frame: number, start: number, duration = 18, easing = EASE_OUT): number =>
  interpolate(frame, [start, start + duration], [0, 1], {...CLAMP, easing});

/** 0→1 的线性进度 */
export const lin = (frame: number, start: number, duration = 18): number =>
  interpolate(frame, [start, start + duration], [0, 1], CLAMP);

/** 弹簧入场（0→1） */
export const pop = (frame: number, fps: number, delay = 0, damping = 18, stiffness = 140, mass = 0.7): number =>
  spring({
    frame: Math.max(0, frame - delay),
    fps,
    config: {damping, stiffness, mass},
  });

/** 区间内淡入淡出（用于镜头切换） */
export const windowOpacity = (
  frame: number,
  inStart: number,
  inDur: number,
  outStart: number,
  outDur: number,
): number => {
  const a = interpolate(frame, [inStart, inStart + inDur], [0, 1], CLAMP);
  const b = interpolate(frame, [outStart, outStart + outDur], [1, 0], CLAMP);
  return Math.min(a, b);
};

export const fmtNum = (n: number): string => Math.round(n).toLocaleString('en-US');
