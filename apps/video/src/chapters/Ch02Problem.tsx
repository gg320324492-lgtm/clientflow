import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {CLAMP, DARK, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {ChapterShell, Enter, IconShield, Pill} from '../components/ui';

const STEPS: {name: string; desc: string}[] = [
  {name: '入站', desc: '受签 Webhook 端点\n归一化后入库'},
  {name: '判定', desc: 'AI 抽取 + 确定性规则\n+ 置信度阈值'},
  {name: '路由', desc: '复合路由分发\n自动通过 / 待复核 / 排除'},
  {name: '复核', desc: '人工复核队列\n结论覆盖与理由留痕'},
  {name: '跟进', desc: '负责人、备注\n完整活动时间线'},
  {name: '许可', desc: '策略版本、时间窗\n抑制名单、退订令牌'},
  {name: '保留 / 擦除', desc: 'DSR 导出与擦除\n审计账本可追溯'},
];

const ChaosCard: React.FC<{
  x: number;
  y: number;
  w: number;
  h: number;
  rot: number;
  title: string;
  delay: number;
  children: React.ReactNode;
}> = ({x, y, w, h, rot, title, delay, children}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 22);
  const float = Math.sin((frame + delay * 3) / 34) * 6;
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y + float,
        width: w,
        height: h,
        borderRadius: 22,
        background: '#141416',
        border: '1px solid #27272a',
        boxShadow: '0 40px 80px -30px rgba(0,0,0,0.8)',
        transform: `rotate(${rot}deg) translateY(${interpolate(t, [0, 1], [40, 0])}px) scale(${interpolate(t, [0, 1], [0.94, 1])})`,
        opacity: t,
        padding: '26px 28px',
        boxSizing: 'border-box',
      }}
    >
      <div style={{display: 'flex', alignItems: 'center', gap: 10, marginBottom: 20}}>
        <span style={{width: 9, height: 9, borderRadius: 99, background: '#fbbf24', display: 'inline-block'}} />
        <span style={{fontSize: 25, fontWeight: 700, color: '#fafafa', letterSpacing: 0.5}}>{title}</span>
      </div>
      {children}
    </div>
  );
};

export const Ch02Problem: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const p = DARK;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);

  // A 阶段：问题；B 阶段：定位
  const aOut = interpolate(frame, [l1 - 12, l1 + 6], [1, 0], CLAMP);
  const bIn = ramp(frame, l1 - 2, 20);
  const stepBase = l1 + 14;
  const auditIn = stepBase + 7 * 15 + 10;

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ============ 阶段 A：散落的问题 ============ */}
      <div style={{position: 'absolute', inset: 0, opacity: aOut, transform: `scale(${interpolate(aOut, [0, 1], [1.04, 1])})`}}>
        <Enter delay={l0 - 6} y={24} style={{position: 'absolute', left: 100, top: 122}}>
          <div style={{fontSize: 60, fontWeight: 700, letterSpacing: -1.6, color: '#fafafa'}}>线索进来之后，答案在哪里？</div>
          <div style={{fontSize: 28, color: '#a1a1aa', marginTop: 16}}>
            资格怎么判断 · 该交给谁 · 什么时候可以联系
          </div>
        </Enter>

        <ChaosCard x={120} y={326} w={480} h={330} rot={-3.5} title="电子表格" delay={l0 + 20}>
          {['公司名', '联系方式', '意向', '来源', '负责人'].map((r, i) => (
            <div key={r} style={{display: 'flex', alignItems: 'center', gap: 14, padding: '11px 0', borderBottom: '1px dashed #2e2e33'}}>
              <span style={{width: 18, height: 18, borderRadius: 4, border: '1.5px solid #3f3f46', display: 'inline-block'}} />
              <span style={{fontSize: 20, color: '#a1a1aa', width: 92}}>{r}</span>
              <span style={{height: 10, borderRadius: 6, background: i % 2 === 0 ? '#2b2b30' : '#222226', width: [180, 120, 150, 90, 140][i], display: 'inline-block'}} />
              {i === 2 || i === 4 ? (
                <span style={{fontSize: 17, color: '#fbbf24', marginLeft: 'auto'}}>待确认</span>
              ) : null}
            </div>
          ))}
        </ChaosCard>

        <ChaosCard x={720} y={280} w={480} h={330} rot={2.6} title="聊天记录" delay={l0 + 34}>
          {[
            {t: '「这个客户挺急的，今天能跟吗？」', me: false},
            {t: '「好像之前有人联系过？」', me: true},
            {t: '「这算合格线索吗？」', me: false},
            {t: '「谁负责跟进来着……」', me: true},
          ].map((m, i) => (
            <div key={i} style={{display: 'flex', justifyContent: m.me ? 'flex-end' : 'flex-start', marginBottom: 12}}>
              <span
                style={{
                  fontSize: 19,
                  color: '#e4e4e7',
                  background: m.me ? '#27272a' : '#1f1f24',
                  border: '1px solid #2e2e33',
                  borderRadius: 14,
                  padding: '9px 14px',
                }}
              >
                {m.t}
              </span>
            </div>
          ))}
        </ChaosCard>

        <ChaosCard x={1310} y={330} w={480} h={330} rot={-2.2} title="个人记忆" delay={l0 + 48}>
          {['资格标准是什么？', '上次谁跟进的？', '现在能发邮件吗？', '这条线索走到哪了？'].map((q) => (
            <div key={q} style={{display: 'flex', alignItems: 'center', gap: 12, padding: '12px 0', borderBottom: '1px dashed #2e2e33'}}>
              <span style={{fontSize: 26, color: '#fbbf24', fontWeight: 700, lineHeight: 1}}>?</span>
              <span style={{fontSize: 21, color: '#d4d4d8'}}>{q}</span>
            </div>
          ))}
        </ChaosCard>

        <Enter delay={l0 + 62} y={18} style={{position: 'absolute', left: 0, right: 0, top: 742, display: 'flex', justifyContent: 'center'}}>
          <div
            style={{
              display: 'flex',
              gap: 18,
              alignItems: 'center',
              fontSize: 34,
              fontWeight: 600,
              color: '#fafafa',
              background: 'rgba(9,9,11,0.7)',
              border: '1px solid #27272a',
              borderRadius: 999,
              padding: '16px 34px',
            }}
          >
            <span>资格？</span>
            <span style={{color: '#52525b'}}>·</span>
            <span>交给谁？</span>
            <span style={{color: '#52525b'}}>·</span>
            <span>何时能联系？</span>
            <span style={{fontSize: 22, color: '#a1a1aa', fontWeight: 500, marginLeft: 8}}>答案散落在表格和聊天记录里</span>
          </div>
        </Enter>
      </div>

      {/* ============ 阶段 B：ClientFlow 的定位 ============ */}
      <div style={{position: 'absolute', inset: 0, opacity: bIn}}>
        <Enter delay={l1 - 4} y={22} style={{position: 'absolute', left: 100, top: 118}}>
          <div style={{fontSize: 54, fontWeight: 700, letterSpacing: -1.4, color: '#fafafa'}}>
            不替代 CRM，而是补上中间这一层
          </div>
        </Enter>

        {/* CRM 与 ClientFlow 层 */}
        <div style={{position: 'absolute', left: 100, top: 222, display: 'flex', alignItems: 'stretch', gap: 20}}>
          <Enter delay={l1 + 2} y={26} style={{width: 520}}>
            <div style={{height: 148, borderRadius: 20, border: '1px solid #27272a', background: '#111113', padding: '24px 28px', boxSizing: 'border-box'}}>
              <div style={{fontSize: 17, letterSpacing: 3, color: '#71717a', fontWeight: 700}}>现有系统</div>
              <div style={{fontSize: 32, fontWeight: 700, color: '#d4d4d8', marginTop: 8}}>CRM · 客户与商机</div>
              <div style={{fontSize: 20, color: '#71717a', marginTop: 6}}>负责成交、续约与客户主数据</div>
            </div>
          </Enter>
          <Enter delay={l1 + 8} y={26} style={{display: 'flex', alignItems: 'center', fontSize: 30, color: '#71717a', fontWeight: 600}}>
            +
          </Enter>
          <Enter delay={l1 + 14} y={26} style={{width: 1170}}>
            <div
              style={{
                height: 148,
                borderRadius: 20,
                border: '1.5px solid #fafafa',
                background: 'linear-gradient(135deg, rgba(250,250,250,0.14), rgba(250,250,250,0.04))',
                padding: '24px 30px',
                boxSizing: 'border-box',
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'center',
                boxShadow: '0 24px 70px -30px rgba(255,255,255,0.28)',
              }}
            >
              <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
                <div
                  style={{
                    width: 36,
                    height: 36,
                    borderRadius: 10,
                    background: '#fafafa',
                    color: '#09090b',
                    fontSize: 15,
                    fontWeight: 700,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  CF
                </div>
                <div style={{fontSize: 33, fontWeight: 700, color: '#fafafa'}}>ClientFlow · 线索运营层</div>
                <Pill p={p} tone="solid" size={18} style={{marginLeft: 8}}>
                  中间这一层
                </Pill>
              </div>
              <div style={{fontSize: 21, color: '#d4d4d8', marginTop: 10}}>
                把线索进入 CRM 之前的每一次判断、放行与拦截，做成可系统化、可审计的闭环
              </div>
            </div>
          </Enter>
        </div>

        {/* 七步闭环卡片 */}
        {STEPS.map((s, i) => {
          const appear = ramp(frame, stepBase + i * 15, 16);
          const x = 100 + i * (232 + 16);
          const highlight = i === 5;
          return (
            <div
              key={s.name}
              style={{
                position: 'absolute',
                left: x,
                top: 412,
                width: 232,
                height: 196,
                borderRadius: 18,
                background: highlight ? 'rgba(250,250,250,0.1)' : '#141416',
                border: `1px solid ${highlight ? 'rgba(250,250,250,0.55)' : '#27272a'}`,
                padding: '20px 20px',
                boxSizing: 'border-box',
                opacity: appear,
                transform: `translateY(${interpolate(appear, [0, 1], [28, 0])}px) scale(${interpolate(appear, [0, 1], [0.94, 1])})`,
              }}
            >
              <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                <span style={{fontSize: 16, fontWeight: 700, letterSpacing: 1.5, color: '#71717a', fontVariantNumeric: 'tabular-nums'}}>
                  {String(i + 1).padStart(2, '0')}
                </span>
                <div style={{width: 26 * appear, height: 2, background: highlight ? '#fafafa' : '#3f3f46', borderRadius: 2}} />
              </div>
              <div style={{fontSize: 29, fontWeight: 700, color: '#fafafa', marginTop: 12, letterSpacing: -0.4}}>{s.name}</div>
              <div style={{fontSize: 17, color: '#a1a1aa', marginTop: 10, lineHeight: 1.45, whiteSpace: 'pre-line'}}>{s.desc}</div>
            </div>
          );
        })}

        {/* 审计条 */}
        <div
          style={{
            position: 'absolute',
            left: 100,
            top: 652,
            width: 1716,
            height: 112,
            borderRadius: 20,
            border: '1px solid #27272a',
            background: '#101012',
            display: 'flex',
            alignItems: 'center',
            gap: 26,
            padding: '0 34px',
            boxSizing: 'border-box',
            opacity: ramp(frame, auditIn, 20),
            transform: `translateY(${interpolate(ramp(frame, auditIn, 20), [0, 1], [22, 0])}px)`,
          }}
        >
          <div
            style={{
              width: 58,
              height: 58,
              borderRadius: 16,
              background: 'rgba(74,222,128,0.12)',
              border: '1px solid rgba(74,222,128,0.3)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#4ade80',
              flexShrink: 0,
            }}
          >
            <IconShield size={30} />
          </div>
          <div style={{fontSize: 31, fontWeight: 700, color: '#fafafa', letterSpacing: -0.3}}>每一步都有记录，可以审计</div>
          <div style={{display: 'flex', gap: 12, marginLeft: 'auto'}}>
            {['审计账本', '只读活动记录', '租户隔离', 'DSR 保留与擦除'].map((c, i) => (
              <div
                key={c}
                style={{
                  fontSize: 21,
                  fontWeight: 600,
                  color: '#e4e4e7',
                  border: '1px solid #2e2e33',
                  background: '#18181b',
                  borderRadius: 999,
                  padding: '10px 20px',
                  opacity: ramp(frame, auditIn + 10 + i * 6, 14),
                }}
              >
                {c}
              </div>
            ))}
          </div>
        </div>

        {/* 收束句 */}
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 812,
            textAlign: 'center',
            fontSize: 27,
            color: '#a1a1aa',
            letterSpacing: 0.8,
            opacity: ramp(frame, auditIn + 34, 22),
          }}
        >
          CRM 负责成交；ClientFlow 负责线索进入成交之前的<span style={{color: '#fafafa', fontWeight: 600}}>每一次判断</span>。
        </div>
      </div>
    </ChapterShell>
  );
};
