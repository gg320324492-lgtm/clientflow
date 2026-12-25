import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {CLAMP, DARK, EASE_OUT, FONT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {ChapterShell} from '../components/ui';

const STEPS = ['入站', '资格判定', '路由', '人工复核', '跟进', '通信许可', '保留 / 擦除'];

export const Ch01Intro: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const p = DARK;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);

  // 品牌区：开场弹簧入场；第二句时整体上移，为流程条让位
  const markIn = ramp(frame, 6, 22);
  const moveUp = ramp(frame, l1 - 8, 26);
  const wordIn = ramp(frame, 16, 22);
  const line1In = ramp(frame, 30, 20);
  const line2In = ramp(frame, l1 + 4, 20);
  const line1Out = interpolate(frame, [l1 - 8, l1 + 8], [1, 0], CLAMP);

  // 流程条
  const stepStart = l1 + 16;
  const stepGap = 11;
  const activeIdx = Math.floor(Math.max(0, frame - stepStart - 20) / 16) % STEPS.length;
  const flowIn = ramp(frame, stepStart - 4, 18);
  const progress = interpolate(frame, [stepStart, stepStart + stepGap * 6 + 30], [0, 1], {
    ...CLAMP,
    easing: EASE_OUT,
  });

  return (
    <ChapterShell ch={ch} p={p} chrome={false} fadeIn={0} fadeOut={10}>
      {/* 顶部小字 */}
      <div
        style={{
          position: 'absolute',
          top: 68,
          width: '100%',
          textAlign: 'center',
          fontSize: 20,
          letterSpacing: 7,
          color: p.faint,
          fontWeight: 600,
          opacity: ramp(frame, 4, 20),
          fontFamily: FONT,
        }}
      >
        PRODUCT INTRO · 2026
      </div>

      {/* 同心圆光环 */}
      <div style={{position: 'absolute', left: 0, right: 0, top: 0, bottom: 0, pointerEvents: 'none'}}>
        {[0, 1, 2].map((i) => {
          const loop = ((frame + i * 46) % 140) / 140;
          return (
            <div
              key={i}
              style={{
                position: 'absolute',
                left: 960 - (210 + loop * 430),
                top: 360 - (210 + loop * 430),
                width: (210 + loop * 430) * 2,
                height: (210 + loop * 430) * 2,
                borderRadius: '50%',
                border: '1px solid rgba(250,250,250,0.09)',
                opacity: (1 - loop) * 0.85 * ramp(frame, 10, 24),
              }}
            />
          );
        })}
      </div>

      {/* 品牌主体 */}
      <div
        style={{
          position: 'absolute',
          left: 0,
          right: 0,
          top: interpolate(moveUp, [0, 1], [300, 168]),
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 34,
            opacity: markIn,
            transform: `scale(${interpolate(markIn, [0, 1], [0.82, 1])}) translateY(${interpolate(markIn, [0, 1], [26, 0])}px)`,
          }}
        >
          <div
            style={{
              width: 132,
              height: 132,
              borderRadius: 34,
              background: '#fafafa',
              color: '#09090b',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 54,
              fontWeight: 700,
              letterSpacing: -2.5,
              boxShadow: '0 0 0 1px rgba(255,255,255,0.2), 0 30px 80px -20px rgba(255,255,255,0.28)',
            }}
          >
            CF
          </div>
          <div
            style={{
              fontSize: 132,
              fontWeight: 700,
              letterSpacing: -5,
              color: '#fafafa',
              lineHeight: 1,
              opacity: wordIn,
              transform: `translateX(${interpolate(wordIn, [0, 1], [-30, 0])}px)`,
            }}
          >
            ClientFlow
          </div>
        </div>

        {/* 标语：第一句 / 第二句 交叉淡入淡出 */}
        <div style={{position: 'relative', height: 66, marginTop: 34, width: 1400, textAlign: 'center'}}>
          <div
            style={{
              position: 'absolute',
              inset: 0,
              fontSize: 42,
              fontWeight: 500,
              color: '#e4e4e7',
              letterSpacing: 2,
              opacity: line1In * line1Out,
              transform: `translateY(${interpolate(ramp(frame, 30, 20), [0, 1], [16, 0])}px)`,
            }}
          >
            CRM 之上的 <span style={{color: '#fff', fontWeight: 700}}>AI 线索运营层</span>
          </div>
          <div
            style={{
              position: 'absolute',
              inset: 0,
              fontSize: 42,
              fontWeight: 500,
              color: '#e4e4e7',
              letterSpacing: 2,
              opacity: line2In,
              transform: `translateY(${interpolate(line2In, [0, 1], [16, 0])}px)`,
            }}
          >
            把线索运营从入站到闭环，<span style={{color: '#fff', fontWeight: 700}}>系统化、可审计</span>
          </div>
        </div>
      </div>

      {/* 七步闭环流程条 */}
      <div
        style={{
          position: 'absolute',
          left: 0,
          right: 0,
          top: 706,
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          gap: 12,
          opacity: flowIn,
        }}
      >
        {STEPS.map((s, i) => {
          const show = ramp(frame, stepStart + i * stepGap, 14);
          const isActive = frame > stepStart + 22 && i === activeIdx;
          return (
            <React.Fragment key={s}>
              {i > 0 ? (
                <div style={{display: 'flex', alignItems: 'center', opacity: show}}>
                  <div
                    style={{
                      width: 34 * progress,
                      height: 2,
                      background: i <= activeIdx ? 'rgba(250,250,250,0.75)' : 'rgba(250,250,250,0.2)',
                      transition: 'none',
                    }}
                  />
                </div>
              ) : null}
              <div
                style={{
                  opacity: show,
                  transform: `translateY(${interpolate(show, [0, 1], [22, 0])}px)`,
                  padding: '15px 24px',
                  borderRadius: 999,
                  border: `1.5px solid ${isActive ? '#fafafa' : 'rgba(250,250,250,0.18)'}`,
                  background: isActive ? '#fafafa' : 'rgba(250,250,250,0.04)',
                  color: isActive ? '#09090b' : '#e4e4e7',
                  fontSize: 25,
                  fontWeight: 600,
                  whiteSpace: 'nowrap',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 10,
                  boxShadow: isActive ? '0 12px 40px -12px rgba(255,255,255,0.4)' : 'none',
                }}
              >
                <span
                  style={{
                    fontSize: 16,
                    fontWeight: 700,
                    letterSpacing: 1,
                    color: isActive ? 'rgba(9,9,11,0.55)' : 'rgba(250,250,250,0.42)',
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {String(i + 1).padStart(2, '0')}
                </span>
                {s}
              </div>
            </React.Fragment>
          );
        })}
      </div>

      {/* 底部说明 */}
      <div
        style={{
          position: 'absolute',
          left: 0,
          right: 0,
          top: 822,
          textAlign: 'center',
          fontSize: 24,
          color: '#a1a1aa',
          letterSpacing: 1.5,
          opacity: ramp(frame, stepStart + 56, 22),
        }}
      >
        入站 · 判定 · 路由 · 复核 · 跟进 · 许可 · 保留 / 擦除 —— 每一步都有记录
      </div>

      {/* 四角细线装饰 */}
      <div style={{position: 'absolute', left: 72, top: 46, width: 54, height: 54, borderLeft: '1.5px solid rgba(250,250,250,0.18)', borderTop: '1.5px solid rgba(250,250,250,0.18)', opacity: ramp(frame, 10, 20)}} />
      <div style={{position: 'absolute', right: 72, bottom: 46, width: 54, height: 54, borderRight: '1.5px solid rgba(250,250,250,0.18)', borderBottom: '1.5px solid rgba(250,250,250,0.18)', opacity: ramp(frame, 10, 20)}} />

      {/* 开场整体柔光 */}
      <AbsoluteFill
        style={{
          pointerEvents: 'none',
          background: 'radial-gradient(ellipse at 50% 42%, rgba(255,255,255,0.08), transparent 55%)',
          opacity: interpolate(markIn, [0, 1], [0, 1]) * (1 - 0.5 * moveUp),
        }}
      />
    </ChapterShell>
  );
};
