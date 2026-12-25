import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, LIGHT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {BrowserShot, Callout, ChapterShell, Enter, IconCheck, IconLock, Pill, Shot} from '../components/ui';

const TABS = ['集成与连接', '团队与角色', '跟进策略', '资格规则', '工作区设置'];

const CONNECTORS = [
  {t: 'CRM 连接', d: '连接器配置、字段映射、连接自测', tone: '#18181b', letter: 'CRM'},
  {t: '邮件连接', d: '发件人身份、Provider 凭据、投递状态', tone: '#3f3f46', letter: 'MAIL'},
  {t: 'Webhook 端点', d: '入站端点、签名密钥、投递记录', tone: '#15803d', letter: 'HOOK'},
];

const FEATURES = ['一次性密钥', '自测', '轮换', '撤销', '投递记录'];

const OTHER_TABS = [
  {t: '团队与角色', d: '成员、角色与账号状态', img: '10-2-settings-team'},
  {t: '跟进策略', d: '跟进节奏与任务规则', img: '10-3-settings-follow-up'},
  {t: '资格规则', d: '阈值与路由规则 · 只读展示', img: '10-4-settings-qualification', lock: true},
  {t: '工作区设置', d: '工作区名称、时区与营业时间', img: '10-5-settings-workspace'},
];

export const Ch08Settings: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = LIGHT;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 10, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 10, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  const activeTab = frame < l1 ? 0 : frame < l2 ? 0 : 1 + Math.min(3, Math.floor(Math.max(0, frame - l2 - 10) / 30));

  return (
    <ChapterShell ch={ch} p={p}>
      {/* 顶部：五个标签页（贯穿全章） */}
      <div style={{position: 'absolute', left: 100, top: 106, display: 'flex', gap: 10}}>
        {TABS.map((t, i) => {
          const active = i === activeTab;
          return (
            <div
              key={t}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 9,
                fontSize: 23,
                fontWeight: 600,
                padding: '11px 22px',
                borderRadius: 999,
                background: active ? '#18181b' : '#ffffff',
                color: active ? '#ffffff' : '#52525b',
                border: `1px solid ${active ? '#18181b' : '#e4e4e7'}`,
                opacity: ramp(frame, 4 + i * 4, 12),
                boxShadow: active ? '0 14px 30px -16px rgba(9,9,11,0.5)' : 'none',
              }}
            >
              {i === 3 ? <IconLock size={18} /> : null}
              {t}
            </div>
          );
        })}
      </div>

      {/* ================= 阶段 1：设置中心总览 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={20} style={{position: 'absolute', left: 100, top: 186}}>
          <div style={{fontSize: 48, fontWeight: 700, letterSpacing: -1.3}}>设置中心把集成和运营规则集中在一起</div>
        </Enter>

        <div style={{position: 'absolute', left: 160, top: 282}}>
          <Enter delay={l0 + 4} y={34}>
            <BrowserShot p={p} name="10-1-settings-integrations" width={1600} height={640} crop={{x: 0, y: 40, w: 1440, h: 534}} url="localhost:3000/settings" />
            <Callout p={p} x={20} y={14} w={1380} h={56} delay={l0 + 26} label="五个标签页：连接、团队、策略、规则、工作区" labelSide="bottom" radius={12} />
          </Enter>
        </div>

        <div style={{position: 'absolute', left: 170, top: 868, display: 'flex', gap: 12, opacity: ramp(frame, l0 + 40, 16)}}>
          <Pill p={p} tone="neutral" size={20}>
            集成与连接
          </Pill>
          <Pill p={p} tone="neutral" size={20}>
            团队与角色
          </Pill>
          <Pill p={p} tone="neutral" size={20}>
            跟进策略
          </Pill>
          <Pill p={p} tone="neutral" size={20} icon={<IconLock size={16} />}>
            资格规则（只读）
          </Pill>
          <Pill p={p} tone="neutral" size={20}>
            工作区设置 · 营业时间
          </Pill>
        </div>
      </div>

      {/* ================= 阶段 2：集成与连接 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 100, top: 186}}>
          <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>CRM · 邮件 · Webhook 端点</div>
        </Enter>

        <div style={{position: 'absolute', left: 100, top: 286, width: 560, display: 'flex', flexDirection: 'column', gap: 14}}>
          {CONNECTORS.map((c, i) => {
            const t = ramp(frame, l1 + 4 + i * 12, 16);
            return (
              <div
                key={c.t}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 18,
                  background: '#ffffff',
                  border: '1px solid #e4e4e7',
                  borderRadius: 18,
                  padding: '18px 20px',
                  boxShadow: '0 16px 40px -32px rgba(9,9,11,0.28)',
                  opacity: t,
                  transform: `translateX(${interpolate(t, [0, 1], [-22, 0])}px)`,
                }}
              >
                <div
                  style={{
                    width: 62,
                    height: 50,
                    borderRadius: 12,
                    background: c.tone,
                    color: '#fff',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: 15,
                    fontWeight: 700,
                    letterSpacing: 0.6,
                    flexShrink: 0,
                  }}
                >
                  {c.letter}
                </div>
                <div>
                  <div style={{fontSize: 26, fontWeight: 700}}>{c.t}</div>
                  <div style={{fontSize: 19, color: '#71717a', marginTop: 3}}>{c.d}</div>
                </div>
                <span style={{marginLeft: 'auto', color: '#15803d'}}>
                  <IconCheck size={24} />
                </span>
              </div>
            );
          })}

          <div style={{display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 8}}>
            {FEATURES.map((f, i) => (
              <div
                key={f}
                style={{
                  fontSize: 21,
                  fontWeight: 600,
                  color: '#18181b',
                  background: '#ffffff',
                  border: '1px solid #d4d4d8',
                  borderRadius: 999,
                  padding: '8px 18px',
                  opacity: ramp(frame, l1 + 56 + i * 7, 12),
                  transform: `translateY(${interpolate(ramp(frame, l1 + 56 + i * 7, 12), [0, 1], [12, 0])}px)`,
                }}
              >
                {f}
              </div>
            ))}
          </div>
        </div>

        {/* 右侧：Webhook 投递记录 + CRM 创建表单 */}
        <div style={{position: 'absolute', left: 740, top: 262}}>
          <Enter delay={l1 + 16} y={30} x={26}>
            <BrowserShot p={p} name="10-1c-settings-webhook-deliveries" width={980} height={600} crop={{x: 240, y: 60, w: 1180, h: 660}} url="localhost:3000/settings" />
            <Callout p={p} x={24} y={34} w={900} h={250} delay={l1 + 44} label="Webhook 端点与投递记录" labelSide="top" radius={12} />
          </Enter>
        </div>
        <div style={{position: 'absolute', left: 1580, top: 650}}>
          <Enter delay={l1 + 58} y={24} x={20}>
            <div style={{transform: 'rotate(2.5deg)'}}>
              <Shot p={p} name="10-1b-settings-crm-create-form" width={270} height={182} crop={{x: 420, y: 200, w: 760, h: 512}} radius={14} />
            </div>
            <div style={{position: 'absolute', right: 8, bottom: -14, fontSize: 16, fontWeight: 700, background: '#18181b', color: '#fff', padding: '5px 10px', borderRadius: 7}}>
              一次性密钥仅展示一次
            </div>
          </Enter>
        </div>
      </div>

      {/* ================= 阶段 3：其余四个标签页 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2} y={20} style={{position: 'absolute', left: 100, top: 186}}>
          <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>团队、策略、规则与工作区</div>
        </Enter>

        <div style={{position: 'absolute', left: 100, top: 292, width: 600, display: 'flex', flexDirection: 'column', gap: 16}}>
          {OTHER_TABS.map((t, i) => {
            const appear = ramp(frame, l2 + 8 + i * 14, 16);
            const active = activeTab === i + 1;
            return (
              <div
                key={t.t}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 16,
                  background: active ? '#18181b' : '#ffffff',
                  color: active ? '#ffffff' : '#09090b',
                  border: `1px solid ${active ? '#18181b' : '#e4e4e7'}`,
                  borderRadius: 18,
                  padding: '18px 22px',
                  opacity: appear,
                  transform: `translateX(${interpolate(appear, [0, 1], [-22, 0])}px)`,
                  boxShadow: active ? '0 22px 44px -24px rgba(9,9,11,0.5)' : '0 14px 34px -30px rgba(9,9,11,0.25)',
                }}
              >
                <span
                  style={{
                    width: 38,
                    height: 38,
                    borderRadius: 11,
                    background: active ? '#fafafa' : '#f4f4f5',
                    color: active ? '#09090b' : '#52525b',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontWeight: 700,
                    fontSize: 18,
                    flexShrink: 0,
                  }}
                >
                  {i + 2}
                </span>
                <div>
                  <div style={{fontSize: 27, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8}}>
                    {t.t}
                    {t.lock ? <IconLock size={19} /> : null}
                  </div>
                  <div style={{fontSize: 19, color: active ? '#a1a1aa' : '#71717a', marginTop: 3}}>{t.d}</div>
                </div>
              </div>
            );
          })}
          <div style={{fontSize: 21, color: '#71717a', marginTop: 6, opacity: ramp(frame, l2 + 80, 16), lineHeight: 1.5}}>
            营业时间决定发送时间窗；资格规则只读展示，修改需走配置发布流程。
          </div>
        </div>

        {/* 2×2 截图 */}
        <div style={{position: 'absolute', left: 760, top: 270, width: 1080, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 20}}>
          {OTHER_TABS.map((t, i) => {
            const t2 = ramp(frame, l2 + 14 + i * 16, 18);
            return (
              <div
                key={t.img}
                style={{
                  opacity: t2,
                  transform: `translateY(${interpolate(t2, [0, 1], [30, 0])}px) scale(${interpolate(t2, [0, 1], [0.96, 1])})`,
                }}
              >
                <Shot p={p} name={t.img} width={530} height={300} radius={16} />
                <div style={{display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 21, fontWeight: 700}}>
                  {t.t}
                  {t.lock ? (
                    <span style={{fontSize: 16, fontWeight: 700, color: '#b45309', background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 6, padding: '1px 8px'}}>只读</span>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </ChapterShell>
  );
};
