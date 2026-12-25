import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, LIGHT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {BrowserShot, Callout, ChapterShell, Enter, IconCheck, IconClock, IconLock, IconMail, IconShield, IconX, Pill, Shot} from '../components/ui';

const CHECKS = [
  {t: '发送时间窗', d: '营业时间 09:00 – 18:00 · 当前可发送', icon: <IconClock size={24} />},
  {t: '频率限制', d: '同一联系人 7 天内最多 2 封', icon: <IconMail size={24} />},
  {t: '抑制名单', d: '退订 / 硬退信 / 手动抑制 · 未命中', icon: <IconX size={22} />},
  {t: '退订令牌', d: '每封唯一 token · 校验有效', icon: <IconLock size={22} />},
];

const GateLayer: React.FC<{i: number; appear: number; frame: number}> = ({i, appear, frame}) => {
  return (
    <div
      style={{
        position: 'absolute',
        left: 22,
        top: 26 + i * 42,
        width: 386,
        height: 36,
        borderRadius: 10,
        background: frame > appear ? '#f0fdf4' : '#f4f4f5',
        border: `1px solid ${frame > appear ? '#bbf7d0' : '#e4e4e7'}`,
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '0 12px',
        boxSizing: 'border-box',
        fontSize: 18,
        fontWeight: 600,
        color: frame > appear ? '#166534' : '#71717a',
        opacity: ramp(frame, appear - 16, 14),
        transform: `translateX(${interpolate(ramp(frame, appear - 16, 14), [0, 1], [-20, 0])}px)`,
      }}
    >
      <span style={{width: 8, height: 8, borderRadius: 99, background: frame > appear ? '#16a34a' : '#d4d4d8', display: 'inline-block'}} />
      {CHECKS[i].t}
      <span style={{marginLeft: 'auto', fontSize: 15, color: frame > appear ? '#15803d' : '#a1a1aa', fontWeight: 700}}>
        {frame > appear ? 'PASS' : '…'}
      </span>
    </div>
  );
};

export const Ch07Consent: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = LIGHT;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);
  const l3 = lineStart(ch, 3);

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 10, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 10, l2 + 4], [1, 0], CLAMP));
  const p3 = Math.min(ramp(frame, l2 - 4, 16), interpolate(frame, [l3 - 10, l3 + 4], [1, 0], CLAMP));
  const p4 = ramp(frame, l3 - 2, 18);

  const pan = interpolate(frame, [l3 + 20, l3 + 190], [0, 480], CLAMP);
  const packetX = interpolate(frame, [l0 + 40, l0 + 110], [300, 1800], CLAMP);

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 阶段 1：发送门 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={20} style={{position: 'absolute', left: 100, top: 118}}>
          <div style={{fontSize: 50, fontWeight: 700, letterSpacing: -1.3}}>能不能发，由通信许可策略把关</div>
          <div style={{fontSize: 25, color: p.muted, marginTop: 10}}>工作流只提出“想发”，策略决定“能不能发、什么时候发、发给谁”</div>
        </Enter>

        {/* SendEmail 节点 */}
        <Enter delay={l0 + 10} y={26} style={{position: 'absolute', left: 110, top: 370}}>
          <div style={{width: 330, height: 150, borderRadius: 22, background: '#ffffff', border: '1px solid #e4e4e7', padding: '22px 24px', boxSizing: 'border-box', boxShadow: p.shadow}}>
            <div style={{fontSize: 16, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>工作流节点</div>
            <div style={{fontSize: 30, fontWeight: 700, marginTop: 6}}>发送邮件</div>
            <div style={{fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 17, color: '#a1a1aa', marginTop: 4}}>SendEmail</div>
            <div style={{fontSize: 19, color: '#71717a', marginTop: 8}}>只声明意图，不直接触达 provider</div>
          </div>
        </Enter>

        {/* 连接线 + 数据包 */}
        <svg width={1920} height={1080} style={{position: 'absolute', inset: 0}}>
          <line x1={440} y1={445} x2={580} y2={445} stroke="#d4d4d8" strokeWidth={3} />
          <line x1={1000} y1={445} x2={1100} y2={445} stroke={frame > l0 + 100 ? '#15803d' : '#d4d4d8'} strokeWidth={3} />
          {frame > l0 + 30 ? <circle cx={packetX} cy={445} r={8} fill={packetX > 600 && packetX < 1000 && frame < l0 + 100 ? '#b45309' : '#15803d'} /> : null}
        </svg>

        {/* 发送门 */}
        <Enter delay={l0 + 26} y={28} scale={0.94} style={{position: 'absolute', left: 580, top: 232}}>
          <div
            style={{
              width: 420,
              height: 436,
              borderRadius: 26,
              background: '#ffffff',
              border: '2px solid #18181b',
              boxShadow: '0 36px 70px -30px rgba(9,9,11,0.45)',
              position: 'relative',
              padding: '24px 24px',
              boxSizing: 'border-box',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', gap: 12}}>
              <div style={{width: 46, height: 46, borderRadius: 13, background: '#18181b', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                <IconShield size={26} />
              </div>
              <div>
                <div style={{fontSize: 27, fontWeight: 700}}>发送门</div>
                <div style={{fontSize: 15, color: '#a1a1aa', fontWeight: 700, letterSpacing: 1.4}}>CONSENT GATE · 策略 v3</div>
              </div>
            </div>
            <div style={{position: 'relative', height: 250, marginTop: 24}}>
              <GateLayer i={0} appear={l0 + 70} frame={frame} />
              <GateLayer i={1} appear={l0 + 82} frame={frame} />
              <GateLayer i={2} appear={l0 + 94} frame={frame} />
              <GateLayer i={3} appear={l0 + 106} frame={frame} />
            </div>
            <div
              style={{
                marginTop: 8,
                textAlign: 'center',
                fontSize: 21,
                fontWeight: 700,
                color: frame > l0 + 106 ? '#15803d' : '#a1a1aa',
                background: frame > l0 + 106 ? '#f0fdf4' : '#f4f4f5',
                border: `1px solid ${frame > l0 + 106 ? '#bbf7d0' : '#e4e4e7'}`,
                borderRadius: 12,
                padding: '10px 0',
              }}
            >
              {frame > l0 + 106 ? '全部通过 → 允许提交 provider' : '正在校验…'}
            </div>
          </div>
        </Enter>

        {/* 收件箱 */}
        <Enter delay={l0 + 44} y={26} style={{position: 'absolute', left: 1120, top: 370}}>
          <div style={{width: 330, height: 150, borderRadius: 22, background: '#ffffff', border: '1px solid #e4e4e7', padding: '22px 24px', boxSizing: 'border-box', boxShadow: p.shadow}}>
            <div style={{fontSize: 16, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>外部副作用</div>
            <div style={{fontSize: 30, fontWeight: 700, marginTop: 6}}>收件箱</div>
            <div style={{fontSize: 19, color: '#71717a', marginTop: 10}}>{frame > l0 + 106 ? '邮件已提交 · 可追踪投递' : '等待发送门放行'}</div>
          </div>
        </Enter>

        {/* 右侧策略版本 */}
        <Enter delay={l0 + 56} y={26} x={24} style={{position: 'absolute', left: 1500, top: 232, width: 330}}>
          <div style={{background: '#18181b', color: '#fafafa', borderRadius: 22, padding: '24px 24px', boxShadow: '0 30px 60px -30px rgba(9,9,11,0.6)'}}>
            <div style={{display: 'flex', alignItems: 'center', gap: 10, fontSize: 17, fontWeight: 700, letterSpacing: 1.6, color: '#a1a1aa'}}>
              <IconLock size={19} /> 策略版本
            </div>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.5, marginTop: 10}}>v3</div>
            <div style={{fontSize: 19, color: '#d4d4d8', marginTop: 6, lineHeight: 1.5}}>当前活动版本 · 不可原地修改</div>
            <div style={{marginTop: 16, borderTop: '1px solid #27272a', paddingTop: 14, fontSize: 17, color: '#a1a1aa', lineHeight: 1.6}}>
              任何改动 = 新建版本
              <br />
              v1 → v2 → v3 全程留痕
            </div>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 110, top: 800, opacity: ramp(frame, l0 + 90, 18)}}>
          <Pill p={p} tone="neutral" size={22} icon={<IconLock size={18} />}>
            发送门由策略驱动的服务端强制执行，绕过工作流无法发出
          </Pill>
        </div>
      </div>

      {/* ================= 阶段 2：四道检查 + 抑制 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>发送门 = 时间窗 + 频率 + 抑制 + 退订</div>
            <div style={{fontSize: 23, color: p.muted}}>策略版本不可原地修改</div>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 100, top: 212, width: 900, display: 'flex', flexDirection: 'column', gap: 14}}>
          {CHECKS.map((c, i) => {
            const t = ramp(frame, l1 + 6 + i * 16, 16);
            return (
              <div
                key={c.t}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 20,
                  background: '#ffffff',
                  border: '1px solid #e4e4e7',
                  borderRadius: 18,
                  padding: '20px 24px',
                  boxShadow: '0 16px 40px -32px rgba(9,9,11,0.28)',
                  opacity: t,
                  transform: `translateX(${interpolate(t, [0, 1], [-24, 0])}px)`,
                }}
              >
                <div style={{width: 50, height: 50, borderRadius: 14, background: '#f4f4f5', border: '1px solid #e4e4e7', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#18181b', flexShrink: 0}}>
                  {c.icon}
                </div>
                <div style={{flex: 1}}>
                  <div style={{fontSize: 27, fontWeight: 700, letterSpacing: -0.3}}>{c.t}</div>
                  <div style={{fontSize: 20, color: '#71717a', marginTop: 4}}>{c.d}</div>
                </div>
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 18,
                    fontWeight: 700,
                    color: '#15803d',
                    background: '#f0fdf4',
                    border: '1px solid #bbf7d0',
                    borderRadius: 999,
                    padding: '6px 14px',
                    opacity: ramp(frame, l1 + 16 + i * 16, 12),
                  }}
                >
                  <IconCheck size={16} /> 通过
                </span>
              </div>
            );
          })}
        </div>

        {/* 抑制名单 + 版本 */}
        <div style={{position: 'absolute', left: 1060, top: 212, width: 780, display: 'flex', flexDirection: 'column', gap: 18}}>
          <Enter delay={l1 + 26} y={24} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '22px 26px', boxShadow: '0 20px 50px -32px rgba(9,9,11,0.3)'}}>
              <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                <div style={{fontSize: 18, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>抑制名单 · SUPPRESSION</div>
                <Pill p={p} tone="bad" size={16}>命中即拦截</Pill>
              </div>
              <div style={{marginTop: 14, display: 'flex', flexDirection: 'column', gap: 8}}>
                {[
                  {e: 'd***@northwind.example', r: '已退订'},
                  {e: 'b***@contoso.example', r: '硬退信'},
                  {e: 'k***@example.org', r: '手动抑制'},
                ].map((r, i) => (
                  <div key={r.e} style={{display: 'flex', alignItems: 'center', gap: 12, background: '#fafafa', border: '1px solid #e4e4e7', borderRadius: 10, padding: '10px 14px', fontSize: 20, opacity: ramp(frame, l1 + 40 + i * 8, 12)}}>
                    <span style={{fontFamily: 'ui-monospace, Consolas, monospace', color: '#27272a'}}>{r.e}</span>
                    <span style={{marginLeft: 'auto', fontSize: 16, fontWeight: 700, color: '#be123c', background: '#fff1f2', border: '1px solid #fecdd3', borderRadius: 7, padding: '2px 9px'}}>{r.r}</span>
                  </div>
                ))}
              </div>
            </div>
          </Enter>

          <Enter delay={l1 + 48} y={24} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '22px 26px', boxShadow: '0 20px 50px -32px rgba(9,9,11,0.3)'}}>
              <div style={{fontSize: 18, fontWeight: 700, letterSpacing: 1.6, color: p.muted}}>退订令牌 · UNSUBSCRIBE TOKEN</div>
              <div style={{marginTop: 12, background: '#18181b', borderRadius: 12, padding: '13px 16px', fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 17, color: '#e4e4e7', overflow: 'hidden', whiteSpace: 'nowrap'}}>
                /unsubscribe?token=<span style={{color: '#86efac'}}>eyJleHAiOjE3OT…</span>
              </div>
              <div style={{fontSize: 20, color: '#71717a', marginTop: 12, lineHeight: 1.5}}>
                每封邮件携带唯一令牌；退订后自动写入抑制名单，后续发送立即被发送门拦截。
              </div>
            </div>
          </Enter>

          <Enter delay={l1 + 66} y={24} x={24}>
            <div style={{display: 'flex', alignItems: 'center', gap: 14, background: '#fafafa', border: '1px dashed #d4d4d8', borderRadius: 16, padding: '16px 20px'}}>
              <IconLock size={22} />
              <span style={{fontSize: 20, fontWeight: 600, color: '#3f3f46'}}>策略版本 v1 / v2 / v3 均不可修改，修改只能新建版本</span>
            </div>
          </Enter>
        </div>
      </div>

      {/* ================= 阶段 3：两种暂停 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2 - 2} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>两种暂停，彼此独立</div>
            <div style={{fontSize: 23, color: p.muted}}>原因必填，写入审计记录</div>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 64, top: 200}}>
          <Enter delay={l2 + 2} y={30} x={-20}>
            <BrowserShot p={p} name="08c-automations-emergency-pause-confirm" width={1000} height={690} url="localhost:3000/automations" />
            <Callout p={p} x={216} y={96} w={766} h={196} delay={l2 + 24} label="暂停自动化" labelSide="top" radius={14} />
            <Callout p={p} x={210} y={404} w={766} h={276} delay={l2 + 42} label="紧急出站暂停 · 仅 OWNER / ADMIN" labelSide="bottom" radius={14} />
          </Enter>
        </div>

        <div style={{position: 'absolute', left: 1120, top: 206, width: 720, display: 'flex', flexDirection: 'column', gap: 18}}>
          <Enter delay={l2 + 22} y={26} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '24px 26px', boxShadow: '0 20px 50px -32px rgba(9,9,11,0.3)'}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 12}}>
                <Pill p={p} size={18}>自动化暂停</Pill>
                <span style={{fontSize: 18, color: p.muted}}>· 影响新触发</span>
              </div>
              <div style={{fontSize: 25, color: '#27272a', marginTop: 12, lineHeight: 1.55}}>
                阻断新的触发；<b>进行中的运行</b>继续按已锁定版本执行，直到自然结束。
              </div>
            </div>
          </Enter>
          <Enter delay={l2 + 38} y={26} x={24}>
            <div style={{background: '#ffffff', border: '2px solid #18181b', borderRadius: 20, padding: '24px 26px', boxShadow: '0 26px 54px -30px rgba(9,9,11,0.4)'}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 12}}>
                <Pill p={p} size={18} tone="solid">紧急出站暂停</Pill>
                <span style={{fontSize: 18, color: p.muted}}>· 影响发送时刻</span>
              </div>
              <div style={{fontSize: 25, color: '#27272a', marginTop: 12, lineHeight: 1.55}}>
                在<b>发送时刻</b>阻断新的 provider 提交；已提交的请求不会被撤回。
              </div>
            </div>
          </Enter>
          <Enter delay={l2 + 56} y={22} x={24}>
            <div style={{display: 'flex', gap: 12, alignItems: 'center'}}>
              <Pill p={p} tone="neutral" size={19} icon={<IconCheck size={16} />}>
                两者相互独立
              </Pill>
              <Pill p={p} tone="neutral" size={19}>
                暂停原因进入审计账本
              </Pill>
            </div>
          </Enter>
        </div>
      </div>

      {/* ================= 阶段 4：活动记录 + 运行详情 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p4}}>
        <Enter delay={l3} y={20} style={{position: 'absolute', left: 100, top: 112}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>活动记录与运行详情</div>
            <Pill p={p} size={19} tone="neutral" icon={<IconLock size={16} />}>
              全程只读
            </Pill>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 60, top: 200}}>
          <Enter delay={l3 + 2} y={30} x={-20}>
            <BrowserShot p={p} name="06-activity" width={790} height={660} url="localhost:3000/activity" />
            <Callout p={p} x={160} y={150} w={564} h={110} delay={l3 + 26} label="运行列表：成功 / 永久失败" labelSide="top" radius={12} />
          </Enter>
        </div>

        {/* 运行详情：滚动预览 */}
        <div style={{position: 'absolute', left: 900, top: 196}}>
          <Enter delay={l3 + 18} y={30} x={24}>
            <div
              style={{
                width: 500,
                borderRadius: 20,
                overflow: 'hidden',
                background: '#fff',
                border: '1px solid rgba(9,9,11,0.12)',
                boxShadow: p.shadow,
              }}
            >
              <div style={{height: 40, display: 'flex', alignItems: 'center', gap: 7, padding: '0 16px', background: '#f4f4f5', borderBottom: '1px solid #e4e4e7'}}>
                <span style={{width: 9, height: 9, borderRadius: 99, background: '#ff5f57', display: 'inline-block'}} />
                <span style={{width: 9, height: 9, borderRadius: 99, background: '#febc2e', display: 'inline-block'}} />
                <span style={{width: 9, height: 9, borderRadius: 99, background: '#28c840', display: 'inline-block'}} />
                <span style={{margin: '0 auto', fontSize: 15, color: p.muted, background: '#fff', border: '1px solid #e4e4e7', borderRadius: 7, padding: '2px 14px'}}>运行详情 · 步骤时间线</span>
                <span style={{width: 44}} />
              </div>
              <Shot p={p} name="07-run-detail" width={500} height={596} crop={{x: 0, y: pan, w: 1440, h: 1716}} radius={0} border={false} shadow={false} />
            </div>
          </Enter>
        </div>

        <div style={{position: 'absolute', left: 1440, top: 206, width: 410, display: 'flex', flexDirection: 'column', gap: 14}}>
          {[
            {t: '步骤时间线', d: '每个节点的开始、结束与耗时'},
            {t: '脱敏输出', d: '展示截断和安全处理后的结果'},
            {t: '重试资格预览', d: '只读判断是否可重试，不执行动作'},
          ].map((x, i) => {
            const t = ramp(frame, l3 + 40 + i * 10, 14);
            return (
              <div key={x.t} style={{background: '#fff', border: '1px solid #e4e4e7', borderRadius: 14, padding: '14px 18px', opacity: t, transform: `translateX(${interpolate(t, [0, 1], [18, 0])}px)`}}>
                <div style={{fontSize: 24, fontWeight: 700}}>{x.t}</div>
                <div style={{fontSize: 18, color: '#71717a', marginTop: 3}}>{x.d}</div>
              </div>
            );
          })}
          <Enter delay={l3 + 72} y={22} x={20}>
            <Shot p={p} name="07c-run-retry-preview" width={400} height={250} crop={{x: 250, y: 60, w: 1150, h: 720}} radius={16} />
            <div style={{fontSize: 18, color: '#71717a', marginTop: 8}}>重试资格预览（只读）</div>
          </Enter>
        </div>
      </div>
    </ChapterShell>
  );
};
