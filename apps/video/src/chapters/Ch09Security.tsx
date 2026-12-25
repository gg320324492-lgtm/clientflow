import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {CLAMP, DARK, ramp} from '../theme';
import {lineStart, TimelineChapter} from '../timeline';
import {ChapterShell, Enter, IconCheck, IconLock, IconShield, Pill} from '../components/ui';

const CI_CHECKS = [
  {t: 'Python', d: 'format · lint · mypy · unit'},
  {t: 'Database', d: '迁移升降级 · 集成测试'},
  {t: 'Web', d: 'lint · types · tests · build'},
  {t: 'Dependencies · Python', d: 'pip-audit · uv.lock'},
  {t: 'Dependencies · Web', d: 'pnpm audit · lockfile'},
  {t: 'Markdown links', d: '文档链接检查'},
  {t: 'Specification hashes', d: '规范哈希未漂移'},
  {t: 'Secret scan', d: 'gitleaks 密钥扫描'},
  {t: 'actionlint', d: '工作流静态检查'},
];

const Matrix: React.FC<{delay: number}> = ({delay}) => {
  const frame = useCurrentFrame();
  const cols = ['工作区 A', '工作区 B', '工作区 C'];
  const rows = ['线索', '复核', '活动', '设置'];
  return (
    <div style={{display: 'grid', gridTemplateColumns: '62px repeat(3, 1fr)', gap: 5, marginTop: 12}}>
      <div />
      {cols.map((c) => (
        <div key={c} style={{fontSize: 11, color: '#71717a', textAlign: 'center', fontWeight: 600}}>
          {c}
        </div>
      ))}
      {rows.map((r, ri) => (
        <React.Fragment key={r}>
          <div style={{fontSize: 12, color: '#a1a1aa', display: 'flex', alignItems: 'center'}}>{r}</div>
          {cols.map((c, ci) => {
            const blocked = ri === ci - 1 || ri === ci;
            const same = ri === ci;
            return (
              <div
                key={c}
                style={{
                  height: 22,
                  borderRadius: 5,
                  background: same ? 'rgba(74,222,128,0.22)' : blocked ? 'rgba(251,113,133,0.16)' : 'rgba(250,250,250,0.05)',
                  border: `1px solid ${same ? 'rgba(74,222,128,0.4)' : blocked ? 'rgba(251,113,133,0.3)' : 'rgba(250,250,250,0.08)'}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 12,
                  color: same ? '#4ade80' : blocked ? '#fb7185' : '#52525b',
                  fontWeight: 700,
                  opacity: ramp(frame, delay + (ri * 3 + ci) * 2, 8),
                }}
              >
                {same ? '✓' : blocked ? '×' : '·'}
              </div>
            );
          })}
        </React.Fragment>
      ))}
    </div>
  );
};

const Pillar: React.FC<{
  x: number;
  y: number;
  title: string;
  en: string;
  delay: number;
  children: React.ReactNode;
}> = ({x, y, title, en, delay, children}) => {
  const frame = useCurrentFrame();
  const t = ramp(frame, delay, 18);
  return (
    <div
      style={{
        position: 'absolute',
        left: x,
        top: y,
        width: 830,
        height: 224,
        borderRadius: 22,
        background: '#141416',
        border: '1px solid #27272a',
        padding: '22px 26px',
        boxSizing: 'border-box',
        opacity: t,
        transform: `translateY(${interpolate(t, [0, 1], [26, 0])}px)`,
      }}
    >
      <div style={{display: 'flex', alignItems: 'baseline', gap: 12}}>
        <div style={{fontSize: 29, fontWeight: 700, color: '#fafafa', letterSpacing: -0.4}}>{title}</div>
        <div style={{fontSize: 14, fontWeight: 700, letterSpacing: 1.6, color: '#71717a'}}>{en}</div>
      </div>
      <div style={{marginTop: 14}}>{children}</div>
    </div>
  );
};

export const Ch09Security: React.FC<{ch: TimelineChapter}> = ({ch}) => {
  const frame = useCurrentFrame();
  const p = DARK;
  const l0 = lineStart(ch, 0);
  const l1 = lineStart(ch, 1);
  const l2 = lineStart(ch, 2);

  const p1 = Math.min(ramp(frame, 0, 14), interpolate(frame, [l1 - 10, l1 + 4], [1, 0], CLAMP));
  const p2 = Math.min(ramp(frame, l1 - 4, 16), interpolate(frame, [l2 - 10, l2 + 4], [1, 0], CLAMP));
  const p3 = ramp(frame, l2 - 2, 18);

  return (
    <ChapterShell ch={ch} p={p}>
      {/* ================= 阶段 1：宣言 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p1}}>
        <Enter delay={l0} y={24} style={{position: 'absolute', left: 110, top: 268, width: 980}}>
          <Pill p={p} size={20} icon={<IconShield size={19} />}>
            SECURITY BY STRUCTURE
          </Pill>
          <div style={{fontSize: 82, fontWeight: 700, letterSpacing: -3, color: '#fafafa', lineHeight: 1.12, marginTop: 26}}>
            安全不是附加项，
            <br />
            而是系统的<span style={{color: '#a1a1aa'}}>基本结构</span>。
          </div>
          <div style={{fontSize: 27, color: '#a1a1aa', marginTop: 26, lineHeight: 1.6}}>
            每一次写操作、每一次跨租户访问、每一次数据导出与擦除，
            <br />
            都由服务端强制约束，并留下可供审计的证据。
          </div>
        </Enter>

        <div style={{position: 'absolute', right: 130, top: 220, width: 560, height: 620}}>
          {[0, 1, 2, 3].map((i) => {
            const r = 90 + i * 54;
            const t = ramp(frame, l0 + 8 + i * 6, 22);
            return (
              <div
                key={i}
                style={{
                  position: 'absolute',
                  left: 280 - r,
                  top: 300 - r,
                  width: r * 2,
                  height: r * 2,
                  borderRadius: '50%',
                  border: '1px solid rgba(250,250,250,0.11)',
                  opacity: t,
                  transform: `scale(${interpolate(t, [0, 1], [0.85, 1])})`,
                }}
              />
            );
          })}
          <div
            style={{
              position: 'absolute',
              left: 280 - 96,
              top: 300 - 96,
              width: 192,
              height: 192,
              borderRadius: 48,
              background: 'linear-gradient(145deg, #27272a, #141416)',
              border: '1px solid #3f3f46',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#fafafa',
              boxShadow: '0 40px 90px -30px rgba(0,0,0,0.9), inset 0 1px 0 rgba(255,255,255,0.12)',
              transform: `scale(${ramp(frame, l0 + 10, 24)})`,
            }}
          >
            <IconShield size={96} stroke={1.6} />
          </div>
          {[
            {t: 'CSRF 双提交', x: 420, y: 56},
            {t: '租户隔离', x: 40, y: 150},
            {t: 'DSR 导出与擦除', x: 420, y: 520},
            {t: '审计账本', x: 20, y: 430},
          ].map((c, i) => {
            const t = ramp(frame, l0 + 34 + i * 8, 16);
            return (
              <div
                key={c.t}
                style={{
                  position: 'absolute',
                  left: c.x,
                  top: c.y,
                  fontSize: 21,
                  fontWeight: 600,
                  color: '#e4e4e7',
                  background: '#18181b',
                  border: '1px solid #3f3f46',
                  borderRadius: 999,
                  padding: '10px 20px',
                  opacity: t,
                  transform: `translateY(${interpolate(t, [0, 1], [16, 0])}px)`,
                  whiteSpace: 'nowrap',
                  boxShadow: '0 18px 40px -20px rgba(0,0,0,0.8)',
                }}
              >
                {c.t}
              </div>
            );
          })}
        </div>
      </div>

      {/* ================= 阶段 2：四根支柱 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p2}}>
        <Pillar x={100} y={204} title="CSRF 双提交令牌" en="DOUBLE-SUBMIT" delay={l1 + 2}>
          <div style={{display: 'flex', alignItems: 'center', gap: 14, fontSize: 21, color: '#d4d4d8'}}>
            <span style={{background: '#1f1f24', border: '1px solid #3f3f46', borderRadius: 10, padding: '9px 14px', fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 18}}>Cookie: cf_csrf</span>
            <span style={{color: '#71717a', fontSize: 24}}>=</span>
            <span style={{background: '#1f1f24', border: '1px solid #3f3f46', borderRadius: 10, padding: '9px 14px', fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 18}}>Header: X-CSRF-Token</span>
            <span style={{color: '#4ade80'}}>
              <IconCheck size={24} />
            </span>
          </div>
          <div style={{fontSize: 20, color: '#a1a1aa', marginTop: 16, lineHeight: 1.5}}>
            所有写请求强制校验；登出同时清除会话与 CSRF Cookie，伪造请求在入口即被拒绝。
          </div>
        </Pillar>

        <Pillar x={990} y={204} title="会话与租户隔离" en="REAL-ROUTE MATRIX" delay={l1 + 16}>
          <div style={{display: 'flex', gap: 24, alignItems: 'flex-start'}}>
            <div style={{fontSize: 20, color: '#a1a1aa', lineHeight: 1.55, flex: 1}}>
              在真实路由上验证跨租户访问矩阵：同租户放行，跨租户一律拒绝，不存在仅靠前端隐藏的边界。
            </div>
            <div style={{width: 330}}>
              <Matrix delay={l1 + 34} />
            </div>
          </div>
        </Pillar>

        <Pillar x={100} y={454} title="数据主体请求（DSR）" en="EXPORT & ERASE" delay={l1 + 30}>
          <div style={{display: 'flex', gap: 14}}>
            {[
              {t: '导出', d: '按主体汇总数据，JSON 交付'},
              {t: '擦除', d: '不可逆清除，保留最小审计'},
            ].map((a) => (
              <div key={a.t} style={{flex: 1, background: '#1b1b1f', border: '1px solid #2e2e33', borderRadius: 14, padding: '14px 18px'}}>
                <div style={{fontSize: 23, fontWeight: 700, color: '#fafafa'}}>{a.t}</div>
                <div style={{fontSize: 19, color: '#a1a1aa', marginTop: 4}}>{a.d}</div>
              </div>
            ))}
          </div>
          <div style={{fontSize: 20, color: '#a1a1aa', marginTop: 14}}>导出与擦除动作均需权限校验，并写入审计账本。</div>
        </Pillar>

        <Pillar x={990} y={454} title="审计账本" en="AUDIT LEDGER" delay={l1 + 44}>
          <div style={{display: 'flex', flexDirection: 'column', gap: 8}}>
            {[
              {a: '复核结论', u: 'owner@example.test', t: '16:31:02'},
              {a: '紧急出站暂停启用', u: 'admin@example.test', t: '16:40:18'},
              {a: 'Webhook 密钥轮换', u: 'admin@example.test', t: '16:45:55'},
            ].map((r, i) => (
              <div key={r.a} style={{display: 'flex', alignItems: 'center', gap: 12, background: '#1b1b1f', border: '1px solid #2e2e33', borderRadius: 10, padding: '9px 14px', fontSize: 19, opacity: ramp(frame, l1 + 60 + i * 8, 12)}}>
                <span style={{color: '#fafafa', fontWeight: 600}}>{r.a}</span>
                <span style={{color: '#71717a', marginLeft: 'auto'}}>{r.u}</span>
                <span style={{color: '#a1a1aa', fontVariantNumeric: 'tabular-nums'}}>{r.t}</span>
              </div>
            ))}
          </div>
        </Pillar>

        <div style={{position: 'absolute', left: 100, right: 100, top: 712, display: 'flex', justifyContent: 'center', gap: 14, opacity: ramp(frame, l1 + 82, 18)}}>
          {['CSRF 双提交', '会话与租户隔离', 'DSR 导出与擦除', '审计账本'].map((t) => (
            <Pill key={t} p={p} size={21} icon={<IconCheck size={17} />}>
              {t}
            </Pill>
          ))}
        </div>
      </div>

      {/* ================= 阶段 3：工程侧质量 ================= */}
      <div style={{position: 'absolute', inset: 0, opacity: p3}}>
        <Enter delay={l2} y={20} style={{position: 'absolute', left: 100, top: 108}}>
          <div style={{display: 'flex', alignItems: 'baseline', gap: 20}}>
            <div style={{fontSize: 46, fontWeight: 700, letterSpacing: -1.2, color: '#fafafa'}}>工程侧：把质量变成可重复的门禁</div>
            <div style={{fontSize: 23, color: '#a1a1aa'}}>CI 九项必需检查 + 镜像扫描</div>
          </div>
        </Enter>

        {/* 九项必需检查 */}
        <Enter delay={l2 + 8} y={26} style={{position: 'absolute', left: 100, top: 192, width: 980}}>
          <div style={{borderRadius: 22, border: '1px solid #27272a', background: '#111113', padding: '20px 22px', boxSizing: 'border-box'}}>
            <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
              <span style={{width: 9, height: 9, borderRadius: 99, background: '#4ade80', display: 'inline-block'}} />
              <span style={{fontSize: 18, fontWeight: 700, letterSpacing: 1.6, color: '#a1a1aa'}}>REQUIRED CHECKS · 合并前全部通过</span>
            </div>
            <div style={{display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 10, marginTop: 14}}>
              {CI_CHECKS.map((c, i) => {
                const t = ramp(frame, l2 + 18 + i * 5, 12);
                return (
                  <div
                    key={c.t}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 10,
                      background: '#18181b',
                      border: '1px solid #2e2e33',
                      borderRadius: 12,
                      padding: '11px 13px',
                      height: 66,
                      boxSizing: 'border-box',
                      opacity: t,
                      transform: `translateY(${interpolate(t, [0, 1], [12, 0])}px)`,
                    }}
                  >
                    <span style={{color: '#4ade80', flexShrink: 0}}>
                      <IconCheck size={19} />
                    </span>
                    <div style={{minWidth: 0}}>
                      <div style={{fontSize: 19, fontWeight: 700, color: '#fafafa', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}}>{c.t}</div>
                      <div style={{fontSize: 14, color: '#a1a1aa', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', marginTop: 1}}>{c.d}</div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </Enter>

        {/* 右侧：镜像扫描 + 限流器 + 测试 */}
        <div style={{position: 'absolute', left: 1110, top: 196, width: 730, display: 'flex', flexDirection: 'column', gap: 14}}>
          <Enter delay={l2 + 46} y={24} x={24}>
            <div style={{background: '#141416', border: '1px solid #27272a', borderRadius: 20, padding: '20px 24px'}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
                <div style={{width: 42, height: 42, borderRadius: 12, background: 'rgba(96,165,250,0.14)', color: '#60a5fa', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                  <IconShield size={24} />
                </div>
                <div>
                  <div style={{fontSize: 25, fontWeight: 700, color: '#fafafa'}}>容器镜像扫描 · Trivy</div>
                  <div style={{fontSize: 17, color: '#a1a1aa'}}>OS 与依赖漏洞扫描，作为信息性检查随 CI 运行</div>
                </div>
              </div>
              <div style={{display: 'flex', gap: 8, marginTop: 14}}>
                {['web image', 'api image', 'worker image'].map((t) => (
                  <span key={t} style={{fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 16, color: '#d4d4d8', background: '#1f1f24', border: '1px solid #2e2e33', borderRadius: 8, padding: '5px 10px'}}>{t}</span>
                ))}
              </div>
            </div>
          </Enter>

          <Enter delay={l2 + 58} y={24} x={24}>
            <div style={{background: '#141416', border: '1px solid #27272a', borderRadius: 20, padding: '20px 24px'}}>
              <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
                <div style={{width: 42, height: 42, borderRadius: 12, background: 'rgba(251,191,36,0.14)', color: '#fbbf24', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                  <IconLock size={22} />
                </div>
                <div>
                  <div style={{fontSize: 25, fontWeight: 700, color: '#fafafa'}}>共享限流器</div>
                  <div style={{fontSize: 17, color: '#a1a1aa'}}>PostgreSQL 固定窗口 · 多副本共享同一限额</div>
                </div>
              </div>
              <div style={{display: 'flex', gap: 8, marginTop: 14, alignItems: 'flex-end', height: 42}}>
                {[30, 48, 38, 62, 54, 74, 64, 84, 72, 90].map((h, i) => (
                  <div key={i} style={{flex: 1, height: h * ramp(frame, l2 + 70 + i * 2, 10), background: i > 6 ? '#fbbf24' : '#3f3f46', borderRadius: '4px 4px 0 0'}} />
                ))}
              </div>
            </div>
          </Enter>

          <Enter delay={l2 + 70} y={24} x={24}>
            <div style={{display: 'flex', gap: 12}}>
              {[
                {n: '完整测试套件', d: '单元 · 集成 · E2E'},
                {n: '可靠性演练', d: '故障与恢复路径验证'},
              ].map((x) => (
                <div key={x.n} style={{flex: 1, background: '#141416', border: '1px solid #27272a', borderRadius: 18, padding: '18px 20px'}}>
                  <div style={{fontSize: 23, fontWeight: 700, color: '#fafafa'}}>{x.n}</div>
                  <div style={{fontSize: 17, color: '#a1a1aa', marginTop: 4}}>{x.d}</div>
                </div>
              ))}
            </div>
          </Enter>
        </div>

        <div style={{position: 'absolute', left: 100, top: 742, display: 'flex', gap: 12, opacity: ramp(frame, l2 + 84, 16)}}>
          <Pill p={p} size={20} icon={<IconCheck size={16} />}>
            九项必需检查全部合并阻塞
          </Pill>
          <Pill p={p} size={20}>
            镜像扫描随 CI 运行
          </Pill>
          <Pill p={p} size={20}>
            共享限流器
          </Pill>
        </div>
      </div>
    </ChapterShell>
  );
};
