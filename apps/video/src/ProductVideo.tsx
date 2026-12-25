import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill,
  Audio,
  continueRender,
  delayRender,
  interpolate,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {timeline, TimelineChapter} from './timeline';
import {Subtitles} from './components/Subtitles';
import {Ch01Intro} from './chapters/Ch01Intro';
import {Ch02Problem} from './chapters/Ch02Problem';
import {Ch03Tour} from './chapters/Ch03Tour';
import {Ch04Leads} from './chapters/Ch04Leads';
import {Ch05Qualify} from './chapters/Ch05Qualify';
import {Ch06Workflow} from './chapters/Ch06Workflow';
import {Ch07Consent} from './chapters/Ch07Consent';
import {Ch08Settings} from './chapters/Ch08Settings';
import {Ch09Security} from './chapters/Ch09Security';
import {Ch10Outro} from './chapters/Ch10Outro';

const CHAPTERS: Record<string, React.FC<{ch: TimelineChapter}>> = {
  ch01: Ch01Intro,
  ch02: Ch02Problem,
  ch03: Ch03Tour,
  ch04: Ch04Leads,
  ch05: Ch05Qualify,
  ch06: Ch06Workflow,
  ch07: Ch07Consent,
  ch08: Ch08Settings,
  ch09: Ch09Security,
  ch10: Ch10Outro,
};

const FONT_CSS = `
@font-face { font-family: 'Inter'; src: url('${staticFile('fonts/Inter-Regular.ttf')}') format('truetype'); font-weight: 400; font-style: normal; font-display: block; }
@font-face { font-family: 'Inter'; src: url('${staticFile('fonts/Inter-Medium.ttf')}') format('truetype'); font-weight: 500; font-style: normal; font-display: block; }
@font-face { font-family: 'Inter'; src: url('${staticFile('fonts/Inter-Bold.ttf')}') format('truetype'); font-weight: 700; font-style: normal; font-display: block; }
@font-face { font-family: 'Inter'; src: url('${staticFile('fonts/Inter-Bold.ttf')}') format('truetype'); font-weight: 600 800; font-style: normal; font-display: block; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
`;

export const ProductVideo: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const [handle] = useState(() => delayRender('加载 Inter 字体'));
  useEffect(() => {
    Promise.all([
      document.fonts.load('400 30px Inter'),
      document.fonts.load('500 30px Inter'),
      document.fonts.load('700 30px Inter'),
    ])
      .catch(() => undefined)
      .then(() => continueRender(handle));
  }, [handle]);

  // 背景音乐：开头 1.5s 淡入，结尾 4s 淡出
  const musicVolume = (f: number) => {
    const fadeIn = interpolate(f, [0, 45], [0, 0.95], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
    const fadeOut = interpolate(f, [durationInFrames - 120, durationInFrames - 6], [1, 0], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    return Math.min(fadeIn, fadeOut);
  };

  return (
    <AbsoluteFill style={{background: '#09090b'}}>
      <style>{FONT_CSS}</style>
      {timeline.chapters.map((ch) => {
        const Comp = CHAPTERS[ch.id];
        if (!Comp) return null;
        return (
          <Sequence key={ch.id} from={ch.startFrame} durationInFrames={ch.durationFrames} name={`${ch.index} ${ch.kicker}`}>
            <Comp ch={ch} />
          </Sequence>
        );
      })}

      {/* 整轨旁白（按时间轴拼接，与字幕同源） */}
      <Audio src={staticFile('audio/voice.mp3')} volume={1} />
      {/* 原创背景音乐：低音量垫底并淡入淡出 */}
      <Audio src={staticFile('audio/music.mp3')} volume={musicVolume} />

      {/* 烧录字幕（全局，位于章节图层之上） */}
      <Subtitles cues={timeline.cues} />
    </AbsoluteFill>
  );
};
