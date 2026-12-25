import raw from './timeline.json';

export type TimelineLine = {
  text: string;
  tag: string;
  audio: string;
  startFrame: number;
  endFrame: number;
  startSec: number;
  endSec: number;
  durationSec: number;
};

export type TimelineChapter = {
  id: string;
  index: string;
  kicker: string;
  title: string;
  subtitle: string;
  startFrame: number;
  durationFrames: number;
  startSec: number;
  durationSec: number;
  leadInSec: number;
  tailSec: number;
  tailExtra: number;
  lines: TimelineLine[];
};

export type TimelineCue = {
  id: number;
  chapterId: string;
  text: string;
  startSec: number;
  endSec: number;
  startFrame: number;
  endFrame: number;
};

export type Timeline = {
  fps: number;
  width: number;
  height: number;
  totalFrames: number;
  totalSec: number;
  chapters: TimelineChapter[];
  cues: TimelineCue[];
};

export const timeline = raw as unknown as Timeline;

/** 章节内某一句旁白的起始帧（相对章节起点） */
export const lineStart = (ch: TimelineChapter, i: number): number => {
  const line = ch.lines[Math.min(i, ch.lines.length - 1)];
  return line.startFrame - ch.startFrame;
};

/** 章节内某一句旁白的结束帧（相对章节起点） */
export const lineEnd = (ch: TimelineChapter, i: number): number => {
  const line = ch.lines[Math.min(i, ch.lines.length - 1)];
  return line.endFrame - ch.startFrame;
};
