import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, LIGHT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {BrowserShot, Callout, ChapterShell, Enter, IconCheck, IconLock, Pill, Shot} from '../components/ui';

const FLOW = [
  {k: '入站', t: 'POST /api/webhooks/website_form', d: '受保护端点 · 幂等去重', tone: '#18181b'},
  {k: '校验', t: '签名与字段归一化', d: '验签 → 解析 → 生成原始事件', tone: '#3f3f46'},
  {k: '入库', t: '线索收件箱', d: '立即出现在列表顶部', tone: '#15803d'},
];

const DIMS = ['关键词', '来源', '资格状态', '生命周期', '负责人', '日期区间'];

const DETAIL_PARTS = ['概览键值对', '四张状态卡', '负责人下拉', '备注与校验', '活动时间线'];

export const Ch04Leads: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = LIGHT;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 12, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 12, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  // 数据包沿连线移动
  const packet = (start: number, seg: number) => {
    const t = ((frame - start) / 46) % 1;
    return t < 0 ? -1 : t;
  };

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 镜头 1：Webhook 入站 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={22} style={{position: 'absolute', left: 104, top: 140, width: 660}}>
          <Pill p={p} size={20}>
            线索入站
          </Pill>
          <div style={{fontSize: 58, fontWeight: 700, letterSpacing: -1.6, marginTop: 22, lineHeight: 1.15}}>
            受保护的 Webhook
            <br />
            直达线索收件箱
          </div>
          <div style={{fontSize: 24, color: p.muted, marginTop: 16}}>验签、归一化、幂等去重，入站后立即可检索</div>
        </Enter>

        {/* 入站流程 */}
        <div style={{position: 'absolute', left: 104, top: 470, width: 660, display: 'flex', flexDirection: 'column', gap: 4}}>
          {FLOW.map((f, i) => {
            const t = ramp(frame, l0 + 24 + i * 16, 18);
            const pk = packet(l0 + 30 + i * 16, i);
            return (
              <React.Fragment key={f.k}>
                {i > 0 ? (
                  <div style={{display: 'flex', alignItems: 'center', height: 34, paddingLeft: 44, position: 'relative'}}>
                    <div style={{width: 2, height: 34, background: '#d4d4d8', position: 'relative'}}>
                      <div
                        style={{
                          position: 'absolute',
                          left: -4,
                          top: pk * 26,
                          width: 10,
                          height: 10,
                          borderRadius: 99,
                          background: '#18181b',
                          opacity: pk >= 0 ? 1 : 0,
                        }}
                      />
                    </div>
                  </div>
                ) : null}
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 18,
                    background: '#ffffff',
                    border: '1px solid #e4e4e7',
                    borderRadius: 18,
                    padding: '18px 22px',
                    boxShadow: '0 18px 44px -28px rgba(9,9,11,0.25)',
                    opacity: t,
                    transform: `translateX(${interpolate(t, [0, 1], [-26, 0])}px)`,
                    height: 96,
                    boxSizing: 'border-box',
                  }}
                >
                  <div
                    style={{
                      width: 48,
                      height: 48,
                      borderRadius: 14,
                      background: f.tone,
                      color: '#ffffff',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontSize: 19,
                      fontWeight: 700,
                      flexShrink: 0,
                    }}
                  >
                    {String(i + 1).padStart(2, '0')}
                  </div>
                  <div style={{minWidth: 0}}>
                    <div style={{fontSize: 19, fontWeight: 700, color: p.muted, letterSpacing: 1.5}}>{f.k}</div>
                    <div style={{fontSize: 25, fontWeight: 700, letterSpacing: -0.3, marginTop: 2, whiteSpace: 'nowrap'}}>{f.t}</div>
                    <div style={{fontSize: 18, color: p.muted, marginTop: 2}}>{f.d}</div>
                  </div>
                  {i === 2 ? (
                    <span style={{marginLeft: 'auto', color: '#15803d'}}>
                      <IconCheck size={28} />
                    </span>
                  ) : null}
                </div>
              </React.Fragment>
            );
          })}
        </div>

        {/* 右侧收件箱截图 */}
        <div style={{position: 'absolute', left: 820, top: 150}}>
          <Enter delay={l0 + 20} y={36} x={30}>
            <BrowserShot p={p} name="03-leads" width={1000} height={700} url="localhost:3000/leads" />
            <Callout p={p} x={200} y={350} w={764} h={66} delay={l0 + 60} label="新线索：Demo Prospect · website_form" labelSide="top" radius={14} />
          </Enter>
        </div>
      </div>

      {/* ================= 镜头 2：六维筛选 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 100, top: 118}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>六维筛选栏</div>
            <div style={{fontSize: 24, color: p.muted}}>自定义 Select 与日历，全程键盘可操作</div>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 80, top: 204}}>
          <Enter delay={l1 + 2} y={30} x={-20}>
            <BrowserShot p={p} name="03-leads" width={1040} height={700} url="localhost:3000/leads" />
            <Callout p={p} x={206} y={136} w={806} h={198} delay={l1 + 18} label="筛选面板：6 个独立维度" labelSide="bottom" radius={14} />
          </Enter>
        </div>

        {/* 维度标签 */}
        <div style={{position: 'absolute', left: 1160, top: 222, width: 690, display: 'flex', flexWrap: 'wrap', gap: 12}}>
          {DIMS.map((d, i) => (
            <div
              key={d}
              style={{
                fontSize: 23,
                fontWeight: 600,
                color: '#18181b',
                background: '#ffffff',
                border: '1px solid #d4d4d8',
                borderRadius: 999,
                padding: '10px 20px',
                opacity: ramp(frame, l1 + 30 + i * 7, 12),
                transform: `translateY(${interpolate(ramp(frame, l1 + 30 + i * 7, 12), [0, 1], [14, 0])}px)`,
              }}
            >
              {d}
            </div>
          ))}
        </div>

        {/* 下拉与日历弹层 */}
        <div style={{position: 'absolute', left: 1160, top: 408, width: 336}}>
          <Enter delay={l1 + 52} y={26} x={20}>
            <Shot p={p} name="03b-leads-select-open" width={336} height={300} crop={{x: 1030, y: 215, w: 420, h: 375}} radius={16} />
            <div style={{fontSize: 21, fontWeight: 600, marginTop: 12}}>自定义 Select · ↑↓ / Home / End / Enter</div>
          </Enter>
        </div>
        <div style={{position: 'absolute', left: 1516, top: 408, width: 336}}>
          <Enter delay={l1 + 66} y={26} x={20}>
            <Shot p={p} name="03c-leads-datepicker-open" width={336} height={300} crop={{x: 830, y: 320, w: 420, h: 375}} radius={16} />
            <div style={{fontSize: 21, fontWeight: 600, marginTop: 12}}>日期日历 · 方向键选日，今天 / 清除</div>
          </Enter>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 1160,
            top: 800,
            width: 692,
            display: 'flex',
            gap: 14,
            opacity: ramp(frame, l1 + 84, 16),
          }}
        >
          <Pill p={p} tone="neutral" size={20}>
            资格状态与生命周期是两个独立维度
          </Pill>
          <Pill p={p} tone="neutral" size={20}>
            日期按 UTC 零点解释
          </Pill>
        </div>
      </div>

      {/* ================= 镜头 3：批量指派 + 线索详情 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2} y={20} style={{position: 'absolute', left: 100, top: 118}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>批量指派 · 线索详情</div>
            <div style={{fontSize: 24, color: p.muted}}>从列表到时间线，信息一屏闭环</div>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 64, top: 204}}>
          <Enter delay={l2 + 2} y={30} x={-20}>
            <BrowserShot p={p} name="03d-leads-bulk-bar" width={900} height={640} crop={{x: 280, y: 60, w: 1130, h: 746}} url="localhost:3000/leads" />
            <Callout p={p} x={8} y={392} w={884} h={56} delay={l2 + 20} label="勾选后弹出批量指派条" labelSide="top" radius={10} />
          </Enter>
        </div>

        {/* 详情页整屏 */}
        <div style={{position: 'absolute', left: 1016, top: 204}}>
          <Enter delay={l2 + 26} y={32} x={26}>
            <div
              style={{
                width: 486,
                borderRadius: 20,
                overflow: 'hidden',
                background: '#fff',
                border: '1px solid rgba(9,9,11,0.12)',
                boxShadow: p.shadow,
              }}
            >
              <div
                style={{
                  height: 40,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 7,
                  padding: '0 16px',
                  background: '#f4f4f5',
                  borderBottom: '1px solid #e4e4e7',
                }}
              >
                <span style={{width: 9, height: 9, borderRadius: 99, background: '#ff5f57', display: 'inline-block'}} />
                <span style={{width: 9, height: 9, borderRadius: 99, background: '#febc2e', display: 'inline-block'}} />
                <span style={{width: 9, height: 9, borderRadius: 99, background: '#28c840', display: 'inline-block'}} />
                <span style={{margin: '0 auto', fontSize: 15, color: p.muted, background: '#fff', border: '1px solid #e4e4e7', borderRadius: 7, padding: '2px 14px'}}>
                  /leads/demo-lead
                </span>
                <span style={{width: 44}} />
              </div>
              <Shot p={p} name="04-lead-detail" width={486} height={649} radius={0} border={false} shadow={false} />
            </div>
          </Enter>
        </div>

        {/* 详情要素 */}
        <div style={{position: 'absolute', left: 1536, top: 236, width: 320, display: 'flex', flexDirection: 'column', gap: 16}}>
          {DETAIL_PARTS.map((d, i) => {
            const t = ramp(frame, l2 + 44 + i * 9, 14);
            return (
              <div
                key={d}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 12,
                  background: '#ffffff',
                  border: '1px solid #e4e4e7',
                  borderRadius: 14,
                  padding: '14px 16px',
                  opacity: t,
                  transform: `translateX(${interpolate(t, [0, 1], [18, 0])}px)`,
                  boxShadow: '0 14px 30px -24px rgba(9,9,11,0.3)',
                }}
              >
                <span
                  style={{
                    width: 30,
                    height: 30,
                    borderRadius: 9,
                    background: '#18181b',
                    color: '#fff',
                    fontSize: 15,
                    fontWeight: 700,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0,
                  }}
                >
                  {i + 1}
                </span>
                <span style={{fontSize: 23, fontWeight: 600}}>{d}</span>
              </div>
            );
          })}
          <div style={{display: 'flex', gap: 8, marginTop: 4, opacity: ramp(frame, l2 + 96, 14)}}>
            <Pill p={p} tone="neutral" size={17} icon={<IconLock size={15} />}>
              只读时间线
            </Pill>
            <Pill p={p} tone="neutral" size={17}>
              可重试评估
            </Pill>
          </div>
        </div>
      </div>
    </ChapterShell>
  );
};
