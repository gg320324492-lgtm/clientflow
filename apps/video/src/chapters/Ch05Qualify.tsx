import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, LIGHT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {Callout, ChapterShell, Enter, IconCheck, IconLock, IconShield, IconSpark, IconX, Pill, Shot} from '../components/ui';

const CARD_W = 524;
const CARD_H = 392;

const StageCard: React.FC<{
  x: number;
  index: string;
  title: string;
  en: string;
  delay: number;
  active: boolean;
  children: React.ReactNode;
}> = ({x, index, title, en, delay, active, children}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 20);
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: 238,
        width: CARD_W,
        height: CARD_H,
        borderRadius: 22,
        background: '#ffffff',
        border: `1.5px solid ${active ? '#18181b' : '#e4e4e7'}`,
        boxShadow: active ? '0 30px 60px -28px rgba(9,9,11,0.4)' : '0 20px 50px -34px rgba(9,9,11,0.25)',
        padding: '24px 26px',
        boxSizing: 'border-box',
        opacity: t,
        transform: `translateY(${interpolate(t, [0, 1], [34, 0])}px) scale(${interpolate(t, [0, 1], [0.96, 1])})`,
      }}
    >
      <div style={{display: 'flex', alignItems: 'center', gap: 12}}>
        <span
          style={{
            width: 38,
            height: 38,
            borderRadius: 11,
            background: '#18181b',
            color: '#fff',
            fontSize: 17,
            fontWeight: 700,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          {index}
        </span>
        <div>
          <div style={{fontSize: 27, fontWeight: 700, letterSpacing: -0.4, lineHeight: 1.1}}>{title}</div>
          <div style={{fontSize: 15, color: '#a1a1aa', fontWeight: 600, letterSpacing: 1.4, marginTop: 2}}>{en}</div>
        </div>
      </div>
      <div style={{marginTop: 20}}>{children}</div>
    </div>
  );
};

const BranchLine: React.FC<{
  d: string;
  delay: number;
  color: string;
  dash?: boolean;
  width?: number;
}> = ({d, delay, color, dash, width = 3}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 26);
  return (
    <path
      d={d}
      fill="none"
      stroke={color}
      strokeWidth={width}
      strokeLinecap="round"
      strokeDasharray={dash ? '7 9' : '1'}
      pathLength={dash ? undefined : 1}
      style={dash ? undefined : {strokeDashoffset: 1 - t}}
      opacity={dash ? t : 1}
    />
  );
};

export const Ch05Qualify: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = LIGHT;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 10, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 10, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  // 置信度仪表
  const gaugeStart = l0 + 132;
  const conf = interpolate(frame, [gaugeStart, gaugeStart + 38], [0, 0.86], {...CLAMP, easing: (v) => 1 - Math.pow(1 - v, 3)});
  const R = 60;
  const CIRC = 2 * Math.PI * R;

  // 复核指针点击
  const clickT = ramp(frame, l2 + 60, 26);
  const submitted = frame > l2 + 92;

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 阶段 1：三重判断 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
            <div style={{fontSize: 48, fontWeight: 700, letterSpacing: -1.3}}>每条线索，经过三重判断</div>
            <div style={{fontSize: 24, color: p.muted}}>AI 抽取 + 确定性规则 + 置信度阈值</div>
          </div>
        </Enter>

        {/* 连接线 */}
        <svg width={1920} height={1080} style={{position: 'absolute', inset: 0, pointerEvents: 'none'}}>
          {[CARD_W + 100, CARD_W + 100 + 28 + CARD_W].map((x, i) => {
            const t = ramp(frame, l0 + 50 + i * 44, 24);
            const pulse = ((frame - l0) % 36) / 36;
            return (
              <React.Fragment key={i}>
                <line x1={x} y1={434} x2={x + 28 * t} y2={434} stroke="#18181b" strokeWidth={3} strokeLinecap="round" />
                {t > 0.95 ? <circle cx={x + 28 * pulse} cy={434} r={5} fill="#18181b" opacity={0.75} /> : null}
              </React.Fragment>
            );
          })}
        </svg>

        {/* 01 AI 抽取 */}
        <StageCard x={98} index="01" title="AI 抽取" en="STRUCTURED EXTRACTION" delay={l0 + 6} active={frame < l0 + 56}>
          <div style={{background: '#f4f4f5', border: '1px solid #e4e4e7', borderRadius: 12, padding: '10px 14px', fontSize: 18, color: '#3f3f46', lineHeight: 1.45}}>
            “Hi, we'd like a product demo and pricing for our team…”
          </div>
          <div style={{marginTop: 14, display: 'flex', flexDirection: 'column', gap: 8}}>
            {[
              {k: 'company', v: 'Northwind Trading'},
              {k: 'intent', v: 'demo_request'},
              {k: 'contact', v: 'email'},
            ].map((f, i) => {
              const t = ramp(frame, l0 + 28 + i * 9, 12);
              return (
                <div
                  key={f.k}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontFamily: 'ui-monospace, Consolas, monospace',
                    fontSize: 19,
                    background: '#fafafa',
                    border: '1px solid #e4e4e7',
                    borderRadius: 9,
                    padding: '7px 12px',
                    opacity: t,
                    transform: `translateX(${interpolate(t, [0, 1], [12, 0])}px)`,
                  }}
                >
                  <span style={{color: '#71717a'}}>{f.k}</span>
                  <span style={{color: '#09090b', fontWeight: 700}}>{f.v}</span>
                </div>
              );
            })}
          </div>
        </StageCard>

        {/* 02 确定性规则 */}
        <StageCard x={CARD_W + 128} index="02" title="确定性规则" en="DETERMINISTIC RULES" delay={l0 + 52} active={frame >= l0 + 56 && frame < l0 + 104}>
          <div style={{display: 'flex', flexDirection: 'column', gap: 10}}>
            {[
              {t: '邮箱格式与域名校验', ok: true},
              {t: '必填字段完整性', ok: true},
              {t: '来源在黑名单内？', ok: false},
              {t: '公司名与邮箱域名一致？', ok: true, note: '冲突 → 复核'},
            ].map((r, i) => {
              const t = ramp(frame, l0 + 70 + i * 9, 12);
              return (
                <div
                  key={r.t}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 12,
                    fontSize: 21,
                    fontWeight: 500,
                    color: '#27272a',
                    opacity: t,
                  }}
                >
                  <span
                    style={{
                      width: 26,
                      height: 26,
                      borderRadius: 8,
                      background: r.ok ? '#f0fdf4' : '#fff1f2',
                      border: `1px solid ${r.ok ? '#bbf7d0' : '#fecdd3'}`,
                      color: r.ok ? '#15803d' : '#be123c',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      flexShrink: 0,
                    }}
                  >
                    {r.ok ? <IconCheck size={16} /> : <IconX size={14} />}
                  </span>
                  <span>{r.t}</span>
                  {r.note ? <span style={{marginLeft: 'auto', fontSize: 15, color: '#b45309', fontWeight: 700}}>{r.note}</span> : null}
                </div>
              );
            })}
          </div>
          <div style={{marginTop: 16, fontSize: 17, color: '#71717a', lineHeight: 1.5}}>
            规则可复现、可解释；同一输入永远得到同一结论。
          </div>
        </StageCard>

        {/* 03 置信度阈值 */}
        <StageCard x={CARD_W * 2 + 158} index="03" title="置信度阈值" en="CONFIDENCE THRESHOLD" delay={l0 + 104} active={frame >= l0 + 108}>
          <div style={{display: 'flex', alignItems: 'center', gap: 26}}>
            <div style={{position: 'relative', width: 150, height: 150, flexShrink: 0}}>
              <svg width={150} height={150} viewBox="0 0 150 150">
                <circle cx={75} cy={75} r={R} fill="none" stroke="#e4e4e7" strokeWidth={13} />
                <circle
                  cx={75}
                  cy={75}
                  r={R}
                  fill="none"
                  stroke={conf >= 0.8 ? '#15803d' : '#b45309'}
                  strokeWidth={13}
                  strokeLinecap="round"
                  strokeDasharray={CIRC}
                  strokeDashoffset={CIRC * (1 - conf)}
                  transform="rotate(-90 75 75)"
                />
              </svg>
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <span style={{fontSize: 40, fontWeight: 700, letterSpacing: -1.5, fontVariantNumeric: 'tabular-nums'}}>{conf.toFixed(2)}</span>
                <span style={{fontSize: 14, color: '#71717a', fontWeight: 600, letterSpacing: 1}}>SCORE</span>
              </div>
            </div>
            <div>
              <div style={{fontSize: 18, color: '#71717a', fontWeight: 600}}>阈值</div>
              <div style={{fontSize: 36, fontWeight: 700, letterSpacing: -1}}>0.80</div>
              <div style={{marginTop: 10, display: 'flex', flexDirection: 'column', gap: 6}}>
                <Pill p={p} tone="good" size={17} icon={<IconCheck size={15} />}>
                  ≥ 阈值：进入路由
                </Pill>
                <Pill p={p} tone="warn" size={17}>
                  &lt; 阈值：强制人工复核
                </Pill>
              </div>
            </div>
          </div>
          <div style={{marginTop: 16, fontSize: 17, color: '#71717a', lineHeight: 1.5}}>
            低置信度永不自动放行；阈值来自资格规则配置，改动会留下版本记录。
          </div>
        </StageCard>

        {/* 底部原则条 */}
        <div
          style={{
            position: 'absolute',
            left: 100,
            right: 100,
            top: 690,
            display: 'flex',
            alignItems: 'center',
            gap: 20,
            background: '#ffffff',
            border: '1px solid #e4e4e7',
            borderRadius: 18,
            padding: '20px 28px',
            opacity: ramp(frame, l0 + 150, 20),
            transform: `translateY(${interpolate(ramp(frame, l0 + 150, 20), [0, 1], [18, 0])}px)`,
            boxShadow: '0 18px 44px -30px rgba(9,9,11,0.25)',
          }}
        >
          <div style={{width: 46, height: 46, borderRadius: 13, background: '#18181b', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0}}>
            <IconSpark size={25} />
          </div>
          <div style={{fontSize: 27, fontWeight: 600, letterSpacing: -0.2}}>
            抽取负责“读懂”，规则负责“确定性”，阈值负责“什么时候必须交给人”。
          </div>
        </div>
      </div>

      {/* ================= 阶段 2：复合路由 + 复核队列 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>复合路由：可疑线索绝不自动放行</div>
            <div style={{fontSize: 23, color: p.muted}}>字段冲突或置信度不足 → 人工复核队列</div>
          </div>
        </Enter>

        {/* 路由图 */}
        <div style={{position: 'absolute', left: 96, top: 214, width: 1010, height: 650}}>
          <svg width={1010} height={650} style={{position: 'absolute', inset: 0}}>
            {/* 主干到三个分支 */}
            <BranchLine d="M 250 330 C 330 330, 330 100, 430 100" delay={l1 + 18} color="#15803d" />
            <BranchLine d="M 250 330 C 330 330, 330 330, 430 330" delay={l1 + 26} color="#b45309" width={4} />
            <BranchLine d="M 250 330 C 330 330, 330 560, 430 560" delay={l1 + 34} color="#71717a" />
          </svg>

          <Enter delay={l1 + 4} y={22} style={{position: 'absolute', left: 0, top: 268}}>
            <div
              style={{
                width: 250,
                height: 126,
                borderRadius: 20,
                background: '#18181b',
                color: '#fff',
                padding: '18px 22px',
                boxSizing: 'border-box',
                boxShadow: '0 26px 50px -24px rgba(9,9,11,0.6)',
              }}
            >
              <div style={{fontSize: 16, letterSpacing: 2, color: '#a1a1aa', fontWeight: 700}}>判定结果</div>
              <div style={{fontSize: 26, fontWeight: 700, marginTop: 6}}>抽取 + 规则 + 置信度</div>
              <div style={{fontSize: 18, color: '#a1a1aa', marginTop: 6}}>路由规则按优先级匹配</div>
            </div>
          </Enter>

          {[
            {y: 44, title: '已确认', desc: '自动通过 · 生命周期 → 新线索', tone: 'good', icon: <IconCheck size={22} />},
            {y: 274, title: '需要人工复核', desc: '字段冲突 · 置信度不足 · 命中复核规则', tone: 'warn', icon: <IconLock size={20} />},
            {y: 504, title: '已排除', desc: '黑名单 / 无效来源 / 规则排除', tone: 'neutral', icon: <IconX size={18} />},
          ].map((b, i) => {
            const t = ramp(frame, l1 + 24 + i * 10, 18);
            const toneStyle =
              b.tone === 'good'
                ? {border: '#bbf7d0', bg: '#f0fdf4', fg: '#15803d'}
                : b.tone === 'warn'
                  ? {border: '#18181b', bg: '#ffffff', fg: '#b45309'}
                  : {border: '#e4e4e7', bg: '#fafafa', fg: '#71717a'};
            return (
              <div
                key={b.title}
                style={{
                  position: 'absolute',
                  left: 430,
                  top: b.y,
                  width: 470,
                  height: 112,
                  borderRadius: 18,
                  border: `${b.tone === 'warn' ? 2 : 1}px solid ${toneStyle.border}`,
                  background: toneStyle.bg,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 16,
                  padding: '0 22px',
                  boxSizing: 'border-box',
                  opacity: t,
                  transform: `translateX(${interpolate(t, [0, 1], [24, 0])}px)`,
                  boxShadow: b.tone === 'warn' ? '0 24px 50px -28px rgba(9,9,11,0.4)' : 'none',
                }}
              >
                <div
                  style={{
                    width: 46,
                    height: 46,
                    borderRadius: 13,
                    background: b.tone === 'warn' ? '#18181b' : '#ffffff',
                    border: `1px solid ${toneStyle.border}`,
                    color: b.tone === 'warn' ? '#fff' : toneStyle.fg,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0,
                  }}
                >
                  {b.icon}
                </div>
                <div>
                  <div style={{fontSize: 26, fontWeight: 700, color: '#09090b', display: 'flex', alignItems: 'center', gap: 10}}>
                    {b.title}
                    {b.tone === 'warn' ? (
                      <span style={{fontSize: 15, background: '#18181b', color: '#fff', padding: '3px 9px', borderRadius: 6, fontWeight: 700}}>强制</span>
                    ) : null}
                  </div>
                  <div style={{fontSize: 18, color: '#71717a', marginTop: 4}}>{b.desc}</div>
                </div>
              </div>
            );
          })}
        </div>

        {/* 右侧：复核队列截图 */}
        <div style={{position: 'absolute', left: 1160, top: 232}}>
          <Enter delay={l1 + 42} y={30} x={26}>
            <div style={{position: 'relative'}}>
              <Shot p={p} name="05-reviews" width={690} height={431} radius={18} />
              <Callout p={p} x={60} y={60} w={566} h={150} delay={l1 + 66} label="复核队列：待复核线索自动出现" labelSide="top" radius={12} />
            </div>
            <div style={{marginTop: 20, background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 16, padding: '16px 20px', boxShadow: '0 18px 44px -30px rgba(9,9,11,0.25)'}}>
              <div style={{fontSize: 18, fontWeight: 700, letterSpacing: 1.5, color: p.muted}}>路由规则示例</div>
              <div style={{fontSize: 21, color: '#27272a', marginTop: 8, lineHeight: 1.55}}>
                <span style={{fontWeight: 700}}>IF</span> 置信度 &lt; 0.80 <span style={{color: '#71717a'}}>OR</span> 字段冲突{' '}
                <span style={{fontWeight: 700}}>THEN</span> 需要人工复核
              </div>
            </div>
          </Enter>
        </div>
      </div>

      {/* ================= 阶段 3：人工复核 + 审计 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>人工复核：看着依据做决定</div>
            <div style={{fontSize: 23, color: p.muted}}>判定依据 · 命中规则 · 结论写入审计</div>
          </div>
        </Enter>

        {/* 复核表单（重绘的交互示意） */}
        <div style={{position: 'absolute', left: 100, top: 208, width: 800}}>
          <Enter delay={l2 + 4} y={30}>
            <div
              style={{
                borderRadius: 24,
                background: '#ffffff',
                border: '1px solid #e4e4e7',
                boxShadow: p.shadow,
                padding: '28px 32px',
                boxSizing: 'border-box',
              }}
            >
              <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                <div>
                  <div style={{fontSize: 17, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>复核队列 · 展开详情</div>
                  <div style={{fontSize: 30, fontWeight: 700, marginTop: 4}}>Demo Prospect · Northwind Trading</div>
                </div>
                <Pill p={p} tone="warn" size={19}>
                  需要复核
                </Pill>
              </div>

              <div style={{display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 18, marginTop: 22}}>
                <div style={{background: '#fafafa', border: '1px solid #e4e4e7', borderRadius: 14, padding: '16px 18px'}}>
                  <div style={{fontSize: 17, fontWeight: 700, letterSpacing: 1.2, color: p.muted}}>判定依据</div>
                  <div style={{fontSize: 20, color: '#27272a', marginTop: 10, lineHeight: 1.6}}>
                    <div>· 置信度 <b>0.62</b>，低于阈值 0.80</div>
                    <div>· 公司名与邮箱域名不一致</div>
                    <div>· 意向：demo_request</div>
                  </div>
                </div>
                <div style={{background: '#fafafa', border: '1px solid #e4e4e7', borderRadius: 14, padding: '16px 18px'}}>
                  <div style={{fontSize: 17, fontWeight: 700, letterSpacing: 1.2, color: p.muted}}>命中规则</div>
                  <div style={{display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 12}}>
                    {['low_confidence', 'domain_mismatch', 'review_required'].map((r) => (
                      <span key={r} style={{fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 17, background: '#fffbeb', border: '1px solid #fde68a', color: '#92400e', borderRadius: 8, padding: '4px 10px', fontWeight: 600}}>
                        {r}
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              <div style={{marginTop: 20}}>
                <div style={{fontSize: 17, fontWeight: 700, letterSpacing: 1.2, color: p.muted}}>复核结论</div>
                <div style={{display: 'flex', gap: 12, marginTop: 10}}>
                  {[
                    {t: '确认合格', on: clickT > 0.82},
                    {t: '需要更多信息', on: false},
                    {t: '排除', on: false},
                  ].map((o) => (
                    <div
                      key={o.t}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 10,
                        fontSize: 22,
                        fontWeight: 600,
                        padding: '11px 18px',
                        borderRadius: 12,
                        border: `1.5px solid ${o.on ? '#18181b' : '#e4e4e7'}`,
                        background: o.on ? '#18181b' : '#ffffff',
                        color: o.on ? '#ffffff' : '#3f3f46',
                      }}
                    >
                      <span style={{width: 18, height: 18, borderRadius: 99, border: `2px solid ${o.on ? '#ffffff' : '#a1a1aa'}`, display: 'inline-flex', alignItems: 'center', justifyContent: 'center'}}>
                        {o.on ? <span style={{width: 8, height: 8, borderRadius: 99, background: '#ffffff', display: 'inline-block'}} /> : null}
                      </span>
                      {o.t}
                    </div>
                  ))}
                </div>
              </div>

              <div style={{marginTop: 18}}>
                <div style={{fontSize: 17, fontWeight: 700, letterSpacing: 1.2, color: p.muted}}>复核理由（必填）</div>
                <div
                  style={{
                    marginTop: 10,
                    minHeight: 76,
                    borderRadius: 12,
                    border: '1.5px solid #d4d4d8',
                    background: '#fafafa',
                    padding: '12px 16px',
                    fontSize: 21,
                    color: '#27272a',
                    lineHeight: 1.5,
                  }}
                >
                  {frame > l2 + 46 ? '已电话确认需求真实，允许进入跟进流程。' : ''}
                </div>
              </div>

              <div style={{display: 'flex', alignItems: 'center', gap: 16, marginTop: 20}}>
                <div
                  style={{
                    fontSize: 23,
                    fontWeight: 700,
                    padding: '13px 28px',
                    borderRadius: 12,
                    background: submitted ? '#15803d' : '#18181b',
                    color: '#fff',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 10,
                  }}
                >
                  {submitted ? <IconCheck size={22} /> : null}
                  {submitted ? '已提交 · 写入审计' : '提交复核结论'}
                </div>
                <div style={{fontSize: 18, color: p.muted, opacity: ramp(frame, l2 + 30, 14)}}>
                  校验失败会聚焦首个错误字段
                </div>
              </div>

              {/* 指针 */}
              <div
                style={{
                  position: 'absolute',
                  left: interpolate(clickT, [0, 1], [760, 320]),
                  top: interpolate(clickT, [0, 1], [470, 472]),
                  width: 34,
                  height: 34,
                  transform: `scale(${1 - 0.15 * Math.sin(Math.min(1, clickT) * Math.PI)})`,
                  opacity: 1 - ramp(frame, l2 + 100, 12),
                  pointerEvents: 'none',
                }}
              >
                <svg viewBox="0 0 24 24" width={34} height={34}>
                  <path d="M5 3l14 8-6.2 1.6L10 19z" fill="#09090b" stroke="#ffffff" strokeWidth="1.6" strokeLinejoin="round" />
                </svg>
              </div>
            </div>
          </Enter>
        </div>

        {/* 右侧：真实界面 + 审计时间线 */}
        <div style={{position: 'absolute', left: 976, top: 218, width: 850, display: 'flex', flexDirection: 'column', gap: 18}}>
          <Enter delay={l2 + 18} y={28} x={24}>
            <div style={{display: 'flex', gap: 18}}>
              <Shot p={p} name="04-lead-detail" width={410} height={280} crop={{x: 250, y: 60, w: 1160, h: 792}} radius={18} />
              <div style={{display: 'flex', flexDirection: 'column', gap: 10, justifyContent: 'center', width: 420}}>
                <div style={{fontSize: 17, letterSpacing: 1.6, fontWeight: 700, color: p.muted}}>复核之后</div>
                {[
                  {t: '线索状态更新为「已确认」', ok: true},
                  {t: '结论与理由进入审计账本', ok: true},
                  {t: '后续动作按路由继续执行', ok: true},
                ].map((x, i) => (
                  <div key={x.t} style={{display: 'flex', alignItems: 'center', gap: 10, fontSize: 22, fontWeight: 500, color: '#27272a', opacity: ramp(frame, l2 + 40 + i * 10, 14)}}>
                    <span style={{color: '#15803d'}}>
                      <IconCheck size={20} />
                    </span>
                    {x.t}
                  </div>
                ))}
              </div>
            </div>
          </Enter>

          <Enter delay={l2 + 42} y={26} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '22px 26px', boxShadow: '0 20px 50px -32px rgba(9,9,11,0.3)'}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 10, fontSize: 18, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>
                <IconShield size={21} /> 审计时间线
              </div>
              <div style={{marginTop: 14, display: 'flex', flexDirection: 'column', gap: 0}}>
                {[
                  {t: '16:25:10', k: 'AI 抽取完成', d: '生成结构化字段与置信度 0.62'},
                  {t: '16:25:11', k: '规则命中 2 项', d: 'low_confidence · domain_mismatch'},
                  {t: '16:25:11', k: '路由至人工复核', d: '运行停在「等待复核」节点'},
                  {t: '16:31:02', k: '人工复核：确认合格', d: 'owner@example.test · 理由已记录'},
                ].map((e, i) => {
                  const t = ramp(frame, l2 + 58 + i * 8, 12);
                  return (
                    <div key={e.t} style={{display: 'flex', gap: 16, opacity: t, transform: `translateX(${interpolate(t, [0, 1], [14, 0])}px)`}}>
                      <div style={{width: 92, flexShrink: 0, fontSize: 18, color: p.muted, fontVariantNumeric: 'tabular-nums', paddingTop: 12, fontWeight: 600}}>{e.t}</div>
                      <div style={{position: 'relative', width: 18, flexShrink: 0}}>
                        <div style={{position: 'absolute', left: 8, top: 22, bottom: i === 3 ? 26 : -4, width: 2, background: '#e4e4e7'}} />
                        <div style={{position: 'absolute', left: 3, top: 16, width: 12, height: 12, borderRadius: 99, background: i === 3 ? '#15803d' : '#18181b', border: '2px solid #fff', boxShadow: '0 0 0 1px #d4d4d8'}} />
                      </div>
                      <div style={{padding: '8px 0 12px'}}>
                        <div style={{fontSize: 22, fontWeight: 600, color: '#09090b'}}>{e.k}</div>
                        <div style={{fontSize: 18, color: p.muted, marginTop: 2}}>{e.d}</div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </Enter>
        </div>
      </div>
    </ChapterShell>
  );
};
