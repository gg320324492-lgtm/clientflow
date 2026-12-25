import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, LIGHT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {BrowserShot, Callout, ChapterShell, Enter, IconCheck, IconLock, IconMail, IconShield, IconX, Pill} from '../components/ui';

const NODES = [
  {cn: '字段校验', en: 'Validate'},
  {cn: '规范化', en: 'Normalize'},
  {cn: '匹配联系人', en: 'ResolveContact'},
  {cn: '资格判定', en: 'Qualify'},
  {cn: '人工复核', en: 'HumanReview'},
  {cn: 'CRM 写入', en: 'CRMUpsert'},
  {cn: '发送邮件', en: 'SendEmail'},
  {cn: '等待至', en: 'WaitUntil'},
  {cn: '终止条件', en: 'StopCondition'},
];

const CanvasNode: React.FC<{
  x: number;
  y: number;
  title: string;
  en: string;
  delay: number;
  w?: number;
  accent?: boolean;
}> = ({x, y, title, en, delay, w = 178, accent}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 14);
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y,
        width: w,
        height: 64,
        borderRadius: 12,
        background: accent ? '#18181b' : '#ffffff',
        border: `1px solid ${accent ? '#18181b' : '#d4d4d8'}`,
        boxShadow: '0 10px 24px -16px rgba(9,9,11,0.4)',
        padding: '8px 12px',
        boxSizing: 'border-box',
        opacity: t,
        transform: `scale(${interpolate(t, [0, 1], [0.9, 1])})`,
      }}
    >
      <div style={{fontSize: 18, fontWeight: 700, color: accent ? '#fff' : '#09090b', lineHeight: 1.1, whiteSpace: 'nowrap'}}>{title}</div>
      <div style={{fontSize: 13, color: accent ? '#a1a1aa' : '#a1a1aa', marginTop: 3, fontFamily: 'ui-monospace, Consolas, monospace'}}>{en}</div>
    </div>
  );
};

const Edge: React.FC<{d: string; delay: number; color?: string}> = ({d, delay, color = '#18181b'}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 16);
  return (
    <path
      d={d}
      fill="none"
      stroke={color}
      strokeWidth={2.4}
      strokeLinecap="round"
      pathLength={1}
      strokeDasharray={1}
      strokeDashoffset={1 - t}
    />
  );
};

export const Ch06Workflow: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = LIGHT;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);
  const dur = ch.durationFrames;

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 12, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 12, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  const graphStart = l0 + 150;
  const blocked = frame > l2 + 120;

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 阶段 1：编辑器 + 九种节点 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>可视化工作流编辑器</div>
            <div style={{fontSize: 24, color: p.muted}}>点阵画布 · 拖拽连线 · 只能使用注册表批准的节点</div>
          </div>
        </Enter>

        {/* 真实编辑器截图 */}
        <div style={{position: 'absolute', left: 64, top: 196}}>
          <Enter delay={l0 + 2} y={30} x={-24}>
            <BrowserShot p={p} name="09-editor" width={770} height={690} crop={{x: 0, y: 40, w: 1440, h: 1170}} url="localhost:3000/automations/editor" />
          </Enter>
        </div>

        {/* 九种节点网格 */}
        <div style={{position: 'absolute', left: 892, top: 190, width: 950}}>
          <div style={{display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12, opacity: ramp(frame, l0 + 24, 14)}}>
            <span style={{fontSize: 20, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>注册表节点</span>
            <span style={{fontSize: 18, fontWeight: 700, background: '#18181b', color: '#fff', borderRadius: 999, padding: '3px 12px'}}>9</span>
          </div>
          <div style={{display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 12}}>
            {NODES.map((n, i) => {
              const t = ramp(frame, l0 + 28 + i * 7, 12);
              return (
                <div
                  key={n.en}
                  style={{
                    height: 74,
                    borderRadius: 14,
                    background: '#ffffff',
                    border: '1px solid #e4e4e7',
                    padding: '11px 16px',
                    boxSizing: 'border-box',
                    opacity: t,
                    transform: `translateY(${interpolate(t, [0, 1], [14, 0])}px)`,
                    boxShadow: '0 12px 28px -24px rgba(9,9,11,0.4)',
                  }}
                >
                  <div style={{fontSize: 23, fontWeight: 700, letterSpacing: -0.2}}>{n.cn}</div>
                  <div style={{fontSize: 14, color: '#a1a1aa', fontFamily: 'ui-monospace, Consolas, monospace', marginTop: 2}}>{n.en}</div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 画布连线条 */}
        <div
          style={{
            position: 'absolute',
            left: 892,
            top: 508,
            width: 950,
            height: 372,
            borderRadius: 20,
            border: '1px solid #e4e4e7',
            background: '#ffffff',
            backgroundImage: 'radial-gradient(rgba(9,9,11,0.14) 1.1px, transparent 1.1px)',
            backgroundSize: '20px 20px',
            boxShadow: '0 24px 50px -34px rgba(9,9,11,0.3)',
            opacity: ramp(frame, graphStart - 10, 16),
            overflow: 'hidden',
          }}
        >
          <div style={{position: 'absolute', left: 20, top: 14, fontSize: 16, fontWeight: 700, letterSpacing: 1.4, color: p.muted}}>
            CANVAS · 拖拽 / 连线 / 校验
          </div>
          <svg width={950} height={372} style={{position: 'absolute', inset: 0}}>
            <Edge d="M 220 188 C 244 188, 244 104, 262 104" delay={graphStart + 30} />
            <Edge d="M 440 104 C 470 104, 470 188, 500 188" delay={graphStart + 42} />
            <Edge d="M 678 188 C 712 188, 712 108, 744 108" delay={graphStart + 54} />
            <Edge d="M 678 188 C 712 188, 712 272, 744 272" delay={graphStart + 60} color="#15803d" />
          </svg>
          <CanvasNode x={30} y={156} title="入站 Webhook" en="trigger" delay={graphStart} w={190} accent />
          <CanvasNode x={262} y={72} title="资格判定" en="qualify" delay={graphStart + 22} />
          <CanvasNode x={500} y={156} title="条件分支" en="StopCondition" delay={graphStart + 34} />
          <CanvasNode x={744} y={76} title="CRM 写入" en="CRMUpsert" delay={graphStart + 48} />
          <CanvasNode x={744} y={240} title="发送邮件" en="SendEmail" delay={graphStart + 54} />

          {/* 流动光点 */}
          {frame > graphStart + 60 ? (
            <>
              {[
                {x1: 220, y1: 188, x2: 262, y2: 104},
                {x1: 440, y1: 104, x2: 500, y2: 188},
                {x1: 678, y1: 188, x2: 744, y2: 272},
              ].map((a, i) => {
                const t = ((frame - graphStart - 60 + i * 14) % 48) / 48;
                return (
                  <circle
                    key={i}
                    cx={interpolate(t, [0, 0.5, 1], [a.x1, (a.x1 + a.x2) / 2, a.x2])}
                    cy={interpolate(t, [0, 0.5, 1], [a.y1, (a.y1 + a.y2) / 2 - 6, a.y2])}
                    r={5}
                    fill={i === 2 ? '#15803d' : '#18181b'}
                    opacity={0.9}
                  />
                );
              })}
            </>
          ) : null}
        </div>
      </div>

      {/* ================= 阶段 2：草稿 · 校验 · 发布 · 回滚 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>草稿可反复校验，发布后不可修改</div>
            <div style={{fontSize: 23, color: p.muted}}>版本历史支持随时回滚</div>
          </div>
        </Enter>

        {/* 右：版本历史真实截图 */}
        <div style={{position: 'absolute', left: 1040, top: 212}}>
          <Enter delay={l1 + 18} y={30} x={26}>
            <BrowserShot p={p} name="09b-editor-version-history" width={800} height={560} crop={{x: 250, y: 70, w: 1150, h: 805}} url="localhost:3000/automations/editor" />
            <Callout p={p} x={40} y={70} w={700} h={150} delay={l1 + 48} label="版本历史：草稿与已发布版本分离" labelSide="top" radius={12} />
          </Enter>
        </div>

        {/* 左：生命周期 */}
        <div style={{position: 'absolute', left: 100, top: 214, width: 860, display: 'flex', flexDirection: 'column', gap: 16}}>
          {[
            {
              tag: '草稿 v2',
              color: '#b45309',
              bg: '#fffbeb',
              bd: '#fde68a',
              title: '反复保存与校验',
              desc: '保存不会生成新版本；校验失败会指出具体节点与字段',
              at: l1 + 6,
            },
            {
              tag: '发布',
              color: '#09090b',
              bg: '#ffffff',
              bd: '#18181b',
              title: '发布为新的不可变版本',
              desc: '已发布版本内容锁定，运行只引用锁定版本',
              at: l1 + 46,
            },
            {
              tag: '回滚',
              color: '#15803d',
              bg: '#f0fdf4',
              bd: '#bbf7d0',
              title: '随时回滚到任一历史版本',
              desc: '回滚同样产生版本记录，动作写入审计',
              at: l1 + 86,
            },
          ].map((s, i) => {
            const t = ramp(frame, s.at, 18);
            return (
              <div
                key={s.tag}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 22,
                  borderRadius: 20,
                  background: '#ffffff',
                  border: `1.5px solid ${i === 1 ? '#18181b' : '#e4e4e7'}`,
                  padding: '22px 26px',
                  boxShadow: i === 1 ? '0 24px 50px -30px rgba(9,9,11,0.35)' : '0 16px 40px -32px rgba(9,9,11,0.25)',
                  opacity: t,
                  transform: `translateX(${interpolate(t, [0, 1], [-26, 0])}px)`,
                }}
              >
                <div style={{width: 46, height: 46, borderRadius: 99, background: '#18181b', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 21, fontWeight: 700, flexShrink: 0}}>
                  {i + 1}
                </div>
                <div style={{flex: 1}}>
                  <div style={{fontSize: 21, fontWeight: 700, color: '#09090b', display: 'flex', alignItems: 'center', gap: 10}}>
                    {s.title}
                    <span style={{fontSize: 15, fontWeight: 700, color: s.color, background: s.bg, border: `1px solid ${s.bd}`, borderRadius: 7, padding: '2px 9px'}}>{s.tag}</span>
                  </div>
                  <div style={{fontSize: 20, color: '#71717a', marginTop: 5}}>{s.desc}</div>
                </div>
                {i === 2 ? (
                  <div style={{color: '#15803d', opacity: ramp(frame, s.at + 20, 12)}}>
                    <IconCheck size={30} />
                  </div>
                ) : null}
              </div>
            );
          })}

          <div style={{display: 'flex', gap: 12, marginTop: 4, opacity: ramp(frame, l1 + 124, 16)}}>
            <Pill p={p} size={19} tone="neutral" icon={<IconLock size={16} />}>
              已发布版本不可修改
            </Pill>
            <Pill p={p} size={19} tone="neutral">
              保存草稿不会生成新版本
            </Pill>
          </div>
        </div>
      </div>

      {/* ================= 阶段 3：fail-closed ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>刻意 fail-closed：没有验证，就没有副作用</div>
            <div style={{fontSize: 23, color: p.muted}}>CRM 写入与发送邮件</div>
          </div>
        </Enter>

        <Enter delay={l2 + 8} y={26} style={{position: 'absolute', left: 100, top: 212}}>
          <div style={{fontSize: 25, color: '#3f3f46', lineHeight: 1.55, width: 800}}>
            这两个节点会产生真实的外部副作用。当配置、凭据或发送门任一校验不通过时，
            它们<span style={{fontWeight: 700, color: '#09090b'}}>拒绝执行并让运行失败</span>，而不是带着猜测继续。
          </div>
        </Enter>

        {[
          {name: 'CRM 写入', en: 'CRMUpsert', subject: 'CRM 记录', icon: <IconShield size={26} />, at: l2 + 22, x: 100},
          {name: '发送邮件', en: 'SendEmail', subject: '收件箱', icon: <IconMail size={26} />, at: l2 + 42, x: 660},
        ].map((n, i) => {
          const t = ramp(frame, n.at, 18);
          return (
            <div
              key={n.en}
              style={{
                position: 'absolute',
                left: n.x,
                top: 420,
                width: 520,
                borderRadius: 22,
                background: '#ffffff',
                border: '1px solid #e4e4e7',
                padding: '24px 26px',
                boxSizing: 'border-box',
                boxShadow: '0 26px 54px -32px rgba(9,9,11,0.35)',
                opacity: t,
                transform: `translateY(${interpolate(t, [0, 1], [30, 0])}px)`,
              }}
            >
              <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
                <div style={{width: 50, height: 50, borderRadius: 14, background: '#18181b', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                  {n.icon}
                </div>
                <div>
                  <div style={{fontSize: 28, fontWeight: 700}}>{n.name}</div>
                  <div style={{fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 16, color: '#a1a1aa'}}>{n.en}</div>
                </div>
                <span style={{marginLeft: 'auto', fontSize: 15, fontWeight: 700, letterSpacing: 1.2, color: '#be123c', background: '#fff1f2', border: '1px solid #fecdd3', borderRadius: 8, padding: '5px 10px'}}>
                  FAIL-CLOSED
                </span>
              </div>

              <div style={{marginTop: 18, display: 'flex', flexDirection: 'column', gap: 8}}>
                {['配置完整且可解析', '凭据有效、未撤销', '发送门 / 策略允许'].map((c, k) => (
                  <div key={c} style={{display: 'flex', alignItems: 'center', gap: 10, fontSize: 21, color: '#3f3f46'}}>
                    <span style={{color: k === 2 && i === 1 ? (blocked ? '#be123c' : '#15803d') : '#15803d'}}>
                      {k === 2 && i === 1 && blocked ? <IconX size={18} /> : <IconCheck size={18} />}
                    </span>
                    {c}
                  </div>
                ))}
              </div>

              <div
                style={{
                  marginTop: 18,
                  borderRadius: 14,
                  padding: '14px 16px',
                  background: blocked ? '#fff1f2' : '#f0fdf4',
                  border: `1px solid ${blocked ? '#fecdd3' : '#bbf7d0'}`,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 12,
                  fontSize: 22,
                  fontWeight: 700,
                  color: blocked ? '#9f1239' : '#166534',
                }}
              >
                {blocked ? <IconX size={22} /> : <IconCheck size={22} />}
                {blocked ? '校验未通过：拒绝执行，不产生外部副作用' : `校验通过：写入${n.subject}`}
              </div>
            </div>
          );
        })}

        {/* 阻断后的结果条 */}
        <div
          style={{
            position: 'absolute',
            left: 100,
            top: 790,
            width: 1080,
            display: 'flex',
            alignItems: 'center',
            gap: 16,
            opacity: ramp(frame, l2 + 118, 16),
            transform: `translateY(${interpolate(ramp(frame, l2 + 118, 16), [0, 1], [16, 0])}px)`,
          }}
        >
          <Pill p={p} tone="bad" size={21} icon={<IconX size={17} />}>
            运行标记为失败
          </Pill>
          <span style={{fontSize: 23, color: '#3f3f46'}}>可重试的失败等待人工处理；永久失败不会自动重放。</span>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 1220,
            top: 420,
            width: 600,
            borderRadius: 22,
            background: '#18181b',
            color: '#fafafa',
            padding: '30px 32px',
            boxSizing: 'border-box',
            opacity: ramp(frame, l2 + 60, 18),
            transform: `translateY(${interpolate(ramp(frame, l2 + 60, 18), [0, 1], [24, 0])}px)`,
            boxShadow: '0 34px 70px -34px rgba(9,9,11,0.7)',
          }}
        >
          <div style={{fontSize: 17, fontWeight: 700, letterSpacing: 2, color: '#a1a1aa'}}>设计原则</div>
          <div style={{fontSize: 38, fontWeight: 700, letterSpacing: -0.8, marginTop: 10, lineHeight: 1.2}}>
            宁可停下，
            <br />
            不可错误地执行。
          </div>
          <div style={{fontSize: 22, color: '#d4d4d8', marginTop: 16, lineHeight: 1.55}}>
            外部副作用无法撤销：已发出的邮件、已写入的 CRM 记录都无法安静收回。
            因此验证失败时，节点只做一件事 —— 停止。
          </div>
        </div>
      </div>
    </ChapterShell>
  );
};
