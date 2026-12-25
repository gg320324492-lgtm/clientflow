import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, DARK, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {ChapterShell, Enter, IconArrow, IconCheck, IconLock, IconShield, Pill} from '../components/ui';

const STEPS = ['入站', '资格判定', '路由', '人工复核', '跟进', '通信许可', '保留 / 擦除'];

export const Ch10Outro: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = DARK;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);
  const dur = ch.durationFrames;

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 10, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 10, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  const sweep = Math.max(0, Math.floor((frame - l0 - 16) / 16)) % STEPS.length;

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 阶段 1：闭环回放 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={22} style={{position: 'absolute', left: 0, right: 0, top: 150, textAlign: 'center'}}>
          <div style={{fontSize: 64, fontWeight: 700, letterSpacing: -1.8, color: '#fafafa'}}>
            每一次判断、放行、拦截，都清晰可见
          </div>
          <div style={{fontSize: 26, color: '#a1a1aa', marginTop: 16}}>从第一条线索进入，到最终归档</div>
        </Enter>

        {/* 闭环轨道 */}
        <div style={{position: 'absolute', left: 0, right: 0, top: 372, display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 10}}>
          {STEPS.map((s, i) => {
            const appear = ramp(frame, l0 + 10 + i * 7, 14);
            const active = sweep === i && frame > l0 + 30;
            return (
              <React.Fragment key={s}>
                {i > 0 ? (
                  <div style={{display: 'flex', alignItems: 'center', opacity: appear}}>
                    <div style={{width: 26, height: 2, background: i <= sweep ? 'rgba(250,250,250,0.8)' : 'rgba(250,250,250,0.2)'}} />
                  </div>
                ) : null}
                <div
                  style={{
                    width: 200,
                    height: 150,
                    borderRadius: 20,
                    background: active ? '#fafafa' : '#141416',
                    border: `1.5px solid ${active ? '#fafafa' : '#27272a'}`,
                    color: active ? '#09090b' : '#e4e4e7',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                    opacity: appear,
                    transform: `translateY(${interpolate(appear, [0, 1], [22, 0])}px)`,
                    boxShadow: active ? '0 18px 50px -16px rgba(255,255,255,0.35)' : 'none',
                  }}
                >
                  <span style={{fontSize: 16, fontWeight: 700, letterSpacing: 1.5, color: active ? 'rgba(9,9,11,0.5)' : '#71717a', fontVariantNumeric: 'tabular-nums'}}>
                    {String(i + 1).padStart(2, '0')}
                  </span>
                  <span style={{fontSize: 27, fontWeight: 700, letterSpacing: -0.3}}>{s}</span>
                  <span style={{fontSize: 15, fontWeight: 600, color: active ? '#15803d' : '#71717a', display: 'inline-flex', alignItems: 'center', gap: 4}}>
                    <IconCheck size={14} /> 有记录
                  </span>
                </div>
              </React.Fragment>
            );
          })}
        </div>

        <div style={{position: 'absolute', left: 0, right: 0, top: 590, display: 'flex', justifyContent: 'center', gap: 16, opacity: ramp(frame, l0 + 90, 18)}}>
          {[
            {t: '可追溯', d: '审计账本记录关键动作与原因'},
            {t: '可解释', d: '判定依据、命中规则、复核理由'},
            {t: '可恢复', d: '版本回滚、重试资格与故障演练'},
          ].map((c, i) => (
            <div
              key={c.t}
              style={{
                width: 420,
                borderRadius: 18,
                background: '#111113',
                border: '1px solid #27272a',
                padding: '18px 22px',
                boxSizing: 'border-box',
                opacity: ramp(frame, l0 + 96 + i * 10, 14),
                transform: `translateY(${interpolate(ramp(frame, l0 + 96 + i * 10, 14), [0, 1], [16, 0])}px)`,
              }}
            >
              <div style={{fontSize: 26, fontWeight: 700, color: '#fafafa'}}>{c.t}</div>
              <div style={{fontSize: 19, color: '#a1a1aa', marginTop: 5}}>{c.d}</div>
            </div>
          ))}
        </div>

        <div style={{position: 'absolute', left: 0, right: 0, top: 768, textAlign: 'center', fontSize: 28, color: '#d4d4d8', opacity: ramp(frame, l0 + 150, 20)}}>
          入站、判定、路由、复核、跟进、许可、保留 / 擦除 —— <span style={{color: '#fafafa', fontWeight: 700}}>一个完整、可审计的闭环</span>
        </div>
      </div>

      {/* ================= 阶段 2：演示边界与访问方式 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 0, right: 0, top: 122, textAlign: 'center'}}>
          <div style={{fontSize: 56, fontWeight: 700, letterSpacing: -1.5, color: '#fafafa'}}>可以在本机一键启动的完整演示项目</div>
          <div style={{fontSize: 25, color: '#a1a1aa', marginTop: 14}}>不是概念原型：界面、后端、规则、发送门、审计与 CI 都在仓库里</div>
        </Enter>

        <div style={{position: 'absolute', left: 110, top: 300, display: 'flex', gap: 26}}>
          {[
            {
              k: '本机演练',
              en: 'LOCAL REHEARSAL',
              t: 'Docker Compose 一键启动',
              d: '演示地址 localhost:3000\n演示数据：Demo Workspace、2 条线索、1 条工作流',
              icon: <IconShield size={28} />,
              at: l1 + 8,
            },
            {
              k: '开源代码',
              en: 'SOURCE CODE',
              t: 'Python · FastAPI · Next.js 16',
              d: '单仓库：backend / apps/web / infra / docs\n本片由 Remotion 声明式视频生成',
              icon: <IconArrow size={28} />,
              at: l1 + 22,
            },
            {
              k: '完整文档',
              en: 'DOCUMENTATION',
              t: '工程文档与界面说明书',
              d: '40 张实景截图的操作说明书\n工程文档覆盖架构、安全与发布边界',
              icon: <IconLock size={28} />,
              at: l1 + 36,
            },
          ].map((c) => {
            const t = ramp(frame, c.at, 18);
            return (
              <div
                key={c.k}
                style={{
                  width: 540,
                  height: 340,
                  borderRadius: 24,
                  background: '#141416',
                  border: '1px solid #27272a',
                  padding: '28px 30px',
                  boxSizing: 'border-box',
                  opacity: t,
                  transform: `translateY(${interpolate(t, [0, 1], [30, 0])}px)`,
                }}
              >
                <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
                  <div style={{width: 54, height: 54, borderRadius: 15, background: '#fafafa', color: '#09090b', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                    {c.icon}
                  </div>
                  <div>
                    <div style={{fontSize: 30, fontWeight: 700, color: '#fafafa'}}>{c.k}</div>
                    <div style={{fontSize: 14, fontWeight: 700, letterSpacing: 1.6, color: '#71717a'}}>{c.en}</div>
                  </div>
                </div>
                <div style={{fontSize: 24, fontWeight: 700, color: '#fafafa', marginTop: 24}}>{c.t}</div>
                <div style={{fontSize: 20, color: '#a1a1aa', marginTop: 10, lineHeight: 1.6, whiteSpace: 'pre-line'}}>{c.d}</div>
              </div>
            );
          })}
        </div>

        {/* 边界说明 */}
        <div
          style={{
            position: 'absolute',
            left: 110,
            right: 110,
            top: 704,
            display: 'flex',
            alignItems: 'center',
            gap: 16,
            background: 'rgba(251,191,36,0.06)',
            border: '1px solid rgba(251,191,36,0.25)',
            borderRadius: 18,
            padding: '18px 24px',
            opacity: ramp(frame, l1 + 54, 18),
          }}
        >
          <Pill p={p} tone="warn" size={19}>
            演示边界
          </Pill>
          <span style={{fontSize: 22, color: '#d4d4d8'}}>
            本机 Docker Compose 演练环境，不包含真实生产凭据、真实客户数据或生产级基础设施；本片仅用于作品集演示。
          </span>
        </div>
      </div>

      {/* ================= 阶段 3：品牌收尾 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <div style={{position: 'absolute', left: 0, right: 0, top: 236, display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
          <div
            style={{
              width: 112,
              height: 112,
              borderRadius: 30,
              background: '#fafafa',
              color: '#09090b',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 46,
              fontWeight: 700,
              letterSpacing: -2.2,
              transform: `scale(${interpolate(ramp(frame, l2, 22), [0, 1], [0.7, 1])})`,
              opacity: ramp(frame, l2, 18),
              boxShadow: '0 0 0 1px rgba(255,255,255,0.18), 0 40px 90px -26px rgba(255,255,255,0.25)',
            }}
          >
            CF
          </div>
          <div style={{fontSize: 108, fontWeight: 700, letterSpacing: -4.5, color: '#fafafa', marginTop: 26, opacity: ramp(frame, l2 + 8, 20)}}>
            ClientFlow
          </div>
          <div style={{fontSize: 32, color: '#d4d4d8', marginTop: 8, letterSpacing: 1.5, opacity: ramp(frame, l2 + 18, 20)}}>
            CRM 之上的 AI 线索运营层
          </div>

          <div style={{display: 'flex', gap: 14, marginTop: 48, opacity: ramp(frame, l2 + 34, 20)}}>
            {[
              {k: '代码', v: 'github.com/gg320324492-lgtm/clientflow'},
              {k: '演示', v: 'localhost:3000'},
              {k: '说明书', v: '界面与按钮操作说明书'},
            ].map((r) => (
              <div key={r.k} style={{display: 'flex', alignItems: 'center', gap: 10, background: '#141416', border: '1px solid #27272a', borderRadius: 999, padding: '12px 22px'}}>
                <span style={{fontSize: 18, fontWeight: 700, color: '#71717a', letterSpacing: 1}}>{r.k}</span>
                <span style={{fontSize: 21, fontWeight: 600, color: '#fafafa'}}>{r.v}</span>
              </div>
            ))}
          </div>

          <div style={{fontSize: 20, color: '#71717a', marginTop: 44, letterSpacing: 1.4, opacity: ramp(frame, l2 + 52, 20)}}>
            让线索运营，成为一门可审计的学问 · CF-217 · 2026
          </div>
        </div>
      </div>
    </ChapterShell>
  );
};
