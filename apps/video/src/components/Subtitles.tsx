import React, {useMemo} from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, FONT} from '../theme';
import {TimelineCue} from '../timeline';

/**
 * 烧录字幕：底部居中半透明深色条（白字对比度 > 13:1），
 * 不遮挡关键界面区域（两两相邻字幕无缝衔接，段落间留白时隐藏）。
 */
export const Subtitles: React.FC<{cues: TimelineCue[]}> = ({cues}) => {
  const frame = useCurrentFrame();
  const cue = useMemo(
    () => cues.find((c) => frame >= c.startFrame && frame < c.endFrame) ?? null,
    [cues, frame],
  );
  if (!cue) return null;
  const fadeIn = interpolate(frame, [cue.startFrame, cue.startFrame + 4], [0, 1], CLAMP);
  const fadeOut = interpolate(frame, [cue.endFrame - 4, cue.endFrame], [1, 0], CLAMP);
  const opacity = Math.min(fadeIn, fadeOut);
  const rise = interpolate(frame, [cue.startFrame, cue.startFrame + 6], [8, 0], {...CLAMP});
  return (
    <AbsoluteFill style={{justifyContent: 'flex-end', alignItems: 'center', pointerEvents: 'none'}}>
      <div
        style={{
          marginBottom: 34,
          maxWidth: 1660,
          padding: '13px 34px 15px',
          borderRadius: 16,
          background: 'rgba(9,9,11,0.84)',
          border: '1px solid rgba(255,255,255,0.14)',
          boxShadow: '0 12px 34px -10px rgba(0,0,0,0.55)',
          color: '#ffffff',
          fontFamily: FONT,
          fontSize: 38,
          fontWeight: 500,
          lineHeight: 1.36,
          letterSpacing: 0.4,
          textAlign: 'center',
          opacity,
          transform: `translateY(${rise}px)`,
          whiteSpace: 'nowrap',
        }}
      >
        {cue.text}
      </div>
    </AbsoluteFill>
  );
};
