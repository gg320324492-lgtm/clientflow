import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {CLAMP, LIGHT, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {BrowserShot, Callout, ChapterShell, Enter, IconCheck, IconLock, Pill, Shot} from '../components/ui';

const FeatureRow: React.FC<{delay: number; title: string; desc: string; light?: boolean}> = ({
  delay,
  title,
  desc,
  light,
}) => (
  <Enter delay={delay} y={18} x={-16}>
    <div style={{display: 'flex', alignItems: 'flex-start', gap: 16}}>
      <div
        style={{
          width: 38,
          height: 38,
          borderRadius: 12,
          background: light ? 'rgba(250,250,250,0.9)' : '#ffffff',
          border: '1px solid #e4e4e7',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: '#09090b',
          marginTop: 2,
          flexShrink: 0,
        }}
      >
        <IconCheck size={20} />
      </div>
      <div>
        <div style={{fontSize: 27, fontWeight: 700, letterSpacing: -0.3, color: '#09090b'}}>{title}</div>
        <div style={{fontSize: 21, color: '#71717a', marginTop: 3}}>{desc}</div>
      </div>
    </div>
  </Enter>
);

export const Ch03Tour: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = LIGHT;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);
  const dur = ch.durationFrames;

  // 三个镜头的显隐
  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 12, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 12, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  // 主截图缓慢推近
  const zoom = (start: number) => interpolate(frame, [start, start + 240], [1, 1.035], CLAMP);

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 镜头 1：登录页 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <div style={{position: 'absolute', left: 108, top: 196, width: 600}}>
          <Enter delay={l0 + 2} y={22}>
            <Pill p={p} size={20}>
              01 · 登录页
            </Pill>
            <div style={{fontSize: 66, fontWeight: 700, letterSpacing: -2, marginTop: 26, lineHeight: 1.12}}>
              正式的分屏
              <br />
              登录界面
            </div>
            <div style={{fontSize: 26, color: p.muted, marginTop: 20, lineHeight: 1.5}}>
              品牌区 + 表单卡片，克制的黑白配色
              <br />
              不处理任何真实凭据，mock 仅限开发环境
            </div>
          </Enter>

          <div style={{marginTop: 40, display: 'flex', flexDirection: 'column', gap: 20}}>
            <FeatureRow delay={l0 + 26} title="中文 / English 即时切换" desc="全站文案共享同一语言状态，并持久化" />
            <FeatureRow delay={l0 + 40} title="亮色 · 暗色 · 跟随系统" desc="三态主题循环，亮暗立即生效" />
            <FeatureRow delay={l0 + 54} title="开发身份入口" desc="backend mock provider 签发会话与 CSRF Cookie" />
          </div>

          <Enter delay={l0 + 76} y={16} style={{marginTop: 36, display: 'flex', gap: 12}}>
            <div style={{display: 'inline-flex', background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 12, padding: 4, gap: 2}}>
              <span style={{padding: '7px 18px', borderRadius: 9, background: '#18181b', color: '#fff', fontSize: 20, fontWeight: 600}}>中文</span>
              <span style={{padding: '7px 18px', borderRadius: 9, color: '#71717a', fontSize: 20, fontWeight: 600}}>English</span>
            </div>
            <div style={{display: 'inline-flex', background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 12, padding: 4, gap: 2}}>
              <span style={{padding: '7px 16px', borderRadius: 9, background: '#18181b', color: '#fff', fontSize: 20, fontWeight: 600}}>跟随系统</span>
              <span style={{padding: '7px 16px', borderRadius: 9, color: '#71717a', fontSize: 20, fontWeight: 600}}>亮色</span>
              <span style={{padding: '7px 16px', borderRadius: 9, color: '#71717a', fontSize: 20, fontWeight: 600}}>暗色</span>
            </div>
          </Enter>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 790,
            top: 150,
            transform: `scale(${zoom(l0)})`,
            transformOrigin: '50% 40%',
          }}
        >
          <Enter delay={l0 + 4} y={34} x={30}>
            <BrowserShot p={p} name="01-login" width={1040} height={720} url="localhost:3000/login" />
          </Enter>
          <div style={{position: 'absolute', right: -26, bottom: -30, opacity: ramp(frame, l0 + 54, 18), transform: `translateY(${interpolate(ramp(frame, l0 + 54, 18), [0, 1], [20, 0])}px)`}}>
            <div style={{transform: 'rotate(2deg)'}}>
              <Shot p={p} name="01c-login-en" width={330} height={222} radius={16} />
            </div>
            <div style={{position: 'absolute', left: 16, bottom: -14, background: '#18181b', color: '#fff', fontSize: 18, fontWeight: 600, padding: '6px 13px', borderRadius: 8}}>
              English · 全站双语
            </div>
          </div>
        </div>
      </div>

      {/* ================= 镜头 2：应用外壳 + 命令面板 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Enter delay={l1 - 2} y={20} style={{position: 'absolute', left: 96, top: 118}}>
          <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2}}>新应用外壳</div>
          <div style={{fontSize: 23, color: p.muted, marginTop: 6}}>侧栏分组清晰，顶栏一触即达</div>
        </Enter>

        <div style={{position: 'absolute', left: 80, top: 224, transform: `scale(${zoom(l1)})`, transformOrigin: '0% 0%'}}>
          <Enter delay={l1} y={30} x={-20}>
            <BrowserShot p={p} name="02-overview" width={1020} height={684} url="localhost:3000/overview" />
            <Callout p={p} x={4} y={52} w={168} h={420} delay={l1 + 22} label="侧栏分组：运营 / 自动化 / 系统" labelSide="bottom" radius={14} />
            <Callout p={p} x={184} y={58} w={268} h={32} delay={l1 + 36} label="Ctrl + K" labelSide="bottom" radius={8} />
            <Callout p={p} x={736} y={58} w={266} h={32} delay={l1 + 50} label="主题 · 语言 · 帮助" labelSide="bottom" radius={8} />
          </Enter>
        </div>

        {/* 右侧：命令面板放大 */}
        <div style={{position: 'absolute', left: 1180, top: 156, width: 670}}>
          <Enter delay={l1 + 56} y={30} x={30}>
            <div style={{display: 'flex', alignItems: 'center', gap: 14, marginBottom: 18}}>
              <div style={{background: '#ffffff', border: '1px solid #d4d4d8', borderBottomWidth: 3, borderRadius: 10, padding: '6px 14px', fontSize: 23, fontWeight: 700}}>
                Ctrl + K
              </div>
              <span style={{fontSize: 25, fontWeight: 600, color: '#3f3f46'}}>搜索页面与操作</span>
            </div>
            <div style={{position: 'relative'}}>
              <div
                style={{
                  position: 'absolute',
                  inset: -14,
                  borderRadius: 30,
                  background: 'linear-gradient(135deg, rgba(9,9,11,0.1), rgba(9,9,11,0.02))',
                  filter: 'blur(4px)',
                }}
              />
              <Shot p={p} name="02d-shell-command-palette" width={650} height={500} crop={{x: 420, y: 95, w: 590, h: 455}} radius={18} style={{position: 'relative'}} />
            </div>
            <div style={{marginTop: 26, display: 'flex', gap: 10, flexWrap: 'wrap'}}>
              {['↑ ↓ 移动', '↵ 选择', 'Esc 关闭', '切换主题 / 语言'].map((t, i) => (
                <div
                  key={t}
                  style={{
                    fontSize: 20,
                    fontWeight: 600,
                    color: '#3f3f46',
                    background: '#ffffff',
                    border: '1px solid #e4e4e7',
                    borderRadius: 999,
                    padding: '8px 16px',
                    opacity: ramp(frame, l1 + 84 + i * 6, 12),
                  }}
                >
                  {t}
                </div>
              ))}
            </div>
          </Enter>
        </div>
      </div>

      {/* ================= 镜头 3：总览 2.0 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2} y={20} style={{position: 'absolute', left: 96, top: 116}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 18}}>
            <div style={{fontSize: 48, fontWeight: 700, letterSpacing: -1.3}}>总览 2.0</div>
            <div style={{fontSize: 25, color: p.muted, fontWeight: 500}}>事件驱动 · 实时计算 · 不缓存</div>
          </div>
        </Enter>

        <div style={{position: 'absolute', left: 76, top: 196, transform: `scale(${zoom(l2)})`, transformOrigin: '0% 0%'}}>
          <Enter delay={l2 + 2} y={34} x={-24}>
            <BrowserShot p={p} name="02-overview" width={1050} height={704} url="localhost:3000/overview" />
            <Callout p={p} x={210} y={250} w={806} h={152} delay={l2 + 34} label="四张运营指标卡" labelSide="top" radius={14} />
            <Callout p={p} x={210} y={544} w={806} h={72} delay={l2 + 70} label="六种资格状态分布（含 0 值）" labelSide="bottom" radius={12} />
          </Enter>
        </div>

        {/* 右侧说明卡 */}
        <div style={{position: 'absolute', left: 1180, top: 190, width: 660, display: 'flex', flexDirection: 'column', gap: 18}}>
          <Enter delay={l2 + 22} y={24} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '22px 26px', boxShadow: '0 18px 44px -26px rgba(9,9,11,0.22)'}}>
              <div style={{fontSize: 18, fontWeight: 700, letterSpacing: 2, color: p.muted}}>运营指标</div>
              <div style={{display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 1fr', gap: 10, marginTop: 16}}>
                {[
                  {k: '线索总数', v: '2'},
                  {k: '待复核', v: '0'},
                  {k: '等待复核', v: '0'},
                  {k: '永久失败', v: '0'},
                ].map((s) => (
                  <div key={s.k} style={{background: '#fafafa', border: '1px solid #e4e4e7', borderRadius: 12, padding: '12px 10px', textAlign: 'center'}}>
                    <div style={{fontSize: 34, fontWeight: 700, letterSpacing: -1, fontVariantNumeric: 'tabular-nums'}}>{s.v}</div>
                    <div style={{fontSize: 16, color: p.muted, marginTop: 2}}>{s.k}</div>
                  </div>
                ))}
              </div>
            </div>
          </Enter>

          <Enter delay={l2 + 40} y={24} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '22px 26px', boxShadow: '0 18px 44px -26px rgba(9,9,11,0.22)'}}>
              <div style={{display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                <div style={{fontSize: 18, fontWeight: 700, letterSpacing: 2, color: p.muted}}>需要关注</div>
                <span style={{fontSize: 19, color: '#15803d', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: 6}}>
                  <span style={{width: 8, height: 8, borderRadius: 99, background: '#16a34a', display: 'inline-block'}} />
                  一切正常
                </span>
              </div>
              <div style={{marginTop: 14, background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 12, padding: '12px 16px', fontSize: 21, color: '#166534', fontWeight: 500}}>
                当前没有需要处理的事项，失败与停在人工复核的运行会集中出现在这里。
              </div>
            </div>
          </Enter>

          <Enter delay={l2 + 58} y={24} x={24}>
            <div style={{background: '#ffffff', border: '1px solid #e4e4e7', borderRadius: 20, padding: '22px 26px', boxShadow: '0 18px 44px -26px rgba(9,9,11,0.22)'}}>
              <div style={{fontSize: 18, fontWeight: 700, letterSpacing: 2, color: p.muted}}>资格状态分布</div>
              <div style={{marginTop: 16, height: 16, borderRadius: 99, overflow: 'hidden', display: 'flex'}}>
                <div style={{width: '50%', background: '#16a34a'}} />
                <div style={{width: '50%', background: '#dc2626'}} />
              </div>
              <div style={{display: 'flex', gap: 18, marginTop: 14, fontSize: 18, color: p.muted, flexWrap: 'wrap'}}>
                <span>● 已确认 1</span>
                <span>● 处理出错 1</span>
                <span style={{opacity: 0.55}}>未开始 0 · 处理中 0 · 需要复核 0 · 已排除 0</span>
              </div>
            </div>
          </Enter>
        </div>

        <div style={{position: 'absolute', left: 1180, top: 830, display: 'flex', gap: 12, opacity: ramp(frame, l2 + 96, 18)}}>
          <Pill p={p} tone="neutral" size={20} icon={<IconLock size={18} />}>
            只读可视化
          </Pill>
          <Pill p={p} tone="neutral" size={20}>
            严格快照以明细页为准
          </Pill>
        </div>
      </div>
    </ChapterShell>
  );
};
