// CF-217 / CF-218：旁白 → 时间轴 → 字幕 → 整轨人声
// 单一事实来源：scripts/narration.json
// 产物：
//   src/timeline.json（Remotion 读取的帧级时间轴）
//   subtitles/clientflow-cf217.zh.srt
//   subtitles/narration.zh.txt
//   public/audio/voice.mp3（逐句按时间轴对齐后的整轨旁白）
// 旁白由 scripts/tts-edge.py（edge-tts · zh-CN-XiaoxiaoNeural）逐句合成到 .cache/voice-edge/
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const NARRATION = path.join(ROOT, 'scripts', 'narration.json');
const RAW_DIR = path.join(ROOT, '.cache', 'voice-edge');
const NORM_DIR = path.join(ROOT, '.cache', 'voice48');
const FORCE_TTS = process.argv.includes('--force-tts');
const SKIP_TTS = process.argv.includes('--skip-tts');

const run = (cmd, args, opts = {}) => {
  const r = spawnSync(cmd, args, {encoding: 'utf8', ...opts});
  if (r.status !== 0) {
    throw new Error(`${cmd} ${args.join(' ')}\n${r.stderr || r.stdout}`);
  }
  return r.stdout.trim();
};

const probeDuration = (file) =>
  parseFloat(
    run('ffprobe', [
      '-v',
      'error',
      '-show_entries',
      'format=duration',
      '-of',
      'default=noprint_wrappers=1:nokey=1',
      file,
    ]),
  );

const narration = JSON.parse(fs.readFileSync(NARRATION, 'utf8'));
const fps = narration.fps;
const gapSec = narration.gapSec;
fs.mkdirSync(RAW_DIR, {recursive: true});
fs.mkdirSync(NORM_DIR, {recursive: true});

// 1. 逐句中文 TTS（edge-tts · 晓晓神经女声）
if (!SKIP_TTS) {
  const python = process.env.PYTHON || 'python';
  const args = [
    path.join(__dirname, 'tts-edge.py'),
    '--narration',
    NARRATION,
    '--out-dir',
    RAW_DIR,
  ];
  if (FORCE_TTS) args.push('--force');
  console.log(run(python, args));
}

// 2. 统一响度/采样率（48kHz 单声道 → 后续混成双声道）
for (const ch of narration.chapters) {
  ch.lines.forEach((_, i) => {
    const tag = `${ch.id}-${String(i + 1).padStart(2, '0')}`;
    const raw = path.join(RAW_DIR, `line-${tag}.mp3`);
    const norm = path.join(NORM_DIR, `line-${tag}.wav`);
    if (!fs.existsSync(raw)) throw new Error(`缺少旁白片段：${raw}（先运行 TTS）`);
    // 裁掉 Edge TTS 每句首尾的静音留白 + 轻量高通去低频隆隆声 + 响度归一化，再统一到 48k 双声道
    run('ffmpeg', [
      '-y',
      '-v',
      'error',
      '-i',
      raw,
      '-af',
      'silenceremove=start_periods=1:start_duration=0:start_threshold=-45dB:start_silence=0.05,areverse,silenceremove=start_periods=1:start_duration=0:start_threshold=-45dB:start_silence=0.10,areverse,highpass=f=70,loudnorm=I=-17:TP=-1.5:LRA=9',
      '-ar',
      '48000',
      '-ac',
      '2',
      norm,
    ]);
  });
}

// 3. 基于真实音频时长计算帧级时间轴
const plainLen = (s) => s.replace(/[，。；：？！、\s]/g, '').length;
const gapLongThreshold = narration.gapLongThreshold ?? 28;
const gapLongExtraSec = narration.gapLongExtraSec ?? 0;
// 句间停顿按句长微调：长句后多留一点气口
const gapAfter = (text) => gapSec + (plainLen(text) > gapLongThreshold ? gapLongExtraSec : 0);
const roundFrame = (sec) => Math.round(sec * fps);
const chapters = [];
const globalLines = [];
let cursorFrame = 0;

narration.chapters.forEach((ch, ci) => {
  const lineDurs = ch.lines.map((_, i) => {
    const tag = `${ch.id}-${String(i + 1).padStart(2, '0')}`;
    return probeDuration(path.join(NORM_DIR, `line-${tag}.wav`));
  });
  const gaps = ch.lines.slice(0, -1).map((text) => gapAfter(text));
  const spoken = lineDurs.reduce((a, b) => a + b, 0) + gaps.reduce((a, b) => a + b, 0);
  const rawDur = ch.leadInSec + spoken + ch.tailSec;
  const durSec = Math.max(ch.minSec, rawDur);
  const startFrame = cursorFrame;
  const durationFrames = roundFrame(durSec);
  const startSec = startFrame / fps;
  // 若 minSec 更长，把富余时间放到尾段（片尾用于收束）
  const tailExtra = durSec - rawDur;
  let localFrame = startFrame + roundFrame(ch.leadInSec);

  const lines = ch.lines.map((text, i) => {
    const tag = `${ch.id}-${String(i + 1).padStart(2, '0')}`;
    const audio = `audio/lines/line-${tag}.mp3`;
    const lineStart = localFrame;
    const lineEnd = lineStart + roundFrame(lineDurs[i]);
    localFrame = lineEnd + (i < ch.lines.length - 1 ? roundFrame(gapAfter(text)) : 0);
    const line = {
      text,
      tag,
      audio,
      startFrame: lineStart,
      endFrame: lineEnd,
      startSec: lineStart / fps,
      endSec: lineEnd / fps,
      durationSec: lineDurs[i],
      cueIds: [],
    };
    globalLines.push({...line, chapterId: ch.id, tag});
    return line;
  });

  chapters.push({
    id: ch.id,
    index: ch.index,
    kicker: ch.kicker,
    title: ch.title,
    subtitle: ch.subtitle,
    startFrame,
    durationFrames,
    startSec,
    durationSec: durationFrames / fps,
    leadInSec: ch.leadInSec,
    tailSec: ch.tailSec + tailExtra,
    tailExtra,
    lines,
  });
  cursorFrame += durationFrames;
});

const totalFrames = cursorFrame;
const totalSec = totalFrames / fps;

// 4. 字幕切分：按标点断句，合并成 ≤26 字的字幕条，时间按字数比例分配
const PUNCT = /([，。；：？！、])/;
const isPunctOnly = (s) => /^[，。；：？！、]+$/.test(s);
const MAX_CUE = 26;

function splitIntoClauses(text) {
  const parts = text.split(PUNCT).filter(Boolean);
  const clauses = [];
  for (let i = 0; i < parts.length; i += 2) {
    const body = parts[i];
    const mark = parts[i + 1] || '';
    if (!body.trim() && !mark) continue;
    clauses.push(body + mark);
  }
  return clauses;
}

function chunkLine(text) {
  const clauses = splitIntoClauses(text);
  const out = [];
  let cur = '';
  for (const c of clauses) {
    if (cur && plainLen(cur + c) > MAX_CUE) {
      out.push(cur);
      cur = '';
    }
    if (plainLen(c) > MAX_CUE + 6) {
      // 超长从句按中点再拆
      const mid = Math.ceil(c.length / 2);
      const a = c.slice(0, mid);
      const b = c.slice(mid);
      if (cur) {
        out.push(cur);
        cur = '';
      }
      // 避免在标点处断开
      const joined = a.endsWith('，') || a.endsWith('、') ? a : a;
      out.push(joined);
      cur = b;
    } else {
      cur += c;
    }
  }
  if (cur) out.push(cur);
  // 去掉末尾顿号/逗号（视觉上更干净），保留句末标点
  return out
    .map((s) => s.replace(/[，、；：]$/, '').trim())
    .filter(Boolean);
}

const cues = [];
let cueNo = 0;
for (const ch of chapters) {
  for (const line of ch.lines) {
    const pieces = chunkLine(line.text);
    const weights = pieces.map((p) => Math.max(1, plainLen(p)));
    const totalW = weights.reduce((a, b) => a + b, 0);
    let acc = 0;
    pieces.forEach((piece, i) => {
      const startSec = line.startSec + (line.durationSec * acc) / totalW;
      acc += weights[i];
      const endSec = line.startSec + (line.durationSec * acc) / totalW;
      cueNo += 1;
      cues.push({
        id: cueNo,
        chapterId: ch.id,
        text: piece,
        startSec: +startSec.toFixed(3),
        endSec: +endSec.toFixed(3),
        startFrame: Math.round(startSec * fps),
        endFrame: Math.round(endSec * fps),
      });
    });
  }
}

// 5. 写 timeline.json
fs.mkdirSync(path.join(ROOT, 'src'), {recursive: true});
const timeline = {
  fps,
  width: narration.width,
  height: narration.height,
  totalFrames,
  totalSec: +totalSec.toFixed(3),
  chapters,
  cues,
};
fs.writeFileSync(
  path.join(ROOT, 'src', 'timeline.json'),
  JSON.stringify(timeline, null, 2) + '\n',
  'utf8',
);

// 6. SRT + 旁白文稿
const srtTime = (sec) => {
  const ms = Math.max(0, Math.round(sec * 1000));
  const h = String(Math.floor(ms / 3600000)).padStart(2, '0');
  const m = String(Math.floor((ms % 3600000) / 60000)).padStart(2, '0');
  const s = String(Math.floor((ms % 60000) / 1000)).padStart(2, '0');
  const r = String(ms % 1000).padStart(3, '0');
  return `${h}:${m}:${s},${r}`;
};
const srt = cues
  .map((c) => `${c.id}\n${srtTime(c.startSec)} --> ${srtTime(c.endSec)}\n${c.text}\n`)
  .join('\n');
fs.mkdirSync(path.join(ROOT, 'subtitles'), {recursive: true});
fs.writeFileSync(
  path.join(ROOT, 'subtitles', 'clientflow-cf217.zh.srt'),
  srt,
  'utf8',
);

let doc = 'ClientFlow 产品介绍视频 · 旁白脚本文稿（CF-217 · CF-218 晓晓配音版）\n';
doc += `总时长约 ${Math.floor(totalSec / 60)} 分 ${Math.round(totalSec % 60)} 秒 · ${fps}fps · ${narration.width}×${narration.height}\n`;
doc += `旁白音色：${narration.voice}（zh-CN，语速 ${narration.rate}，音高 ${narration.pitch}）\n\n`;
for (const ch of chapters) {
  doc += `【${ch.index} ${ch.kicker}】${ch.title}（${ch.startSec.toFixed(1)}s – ${(ch.startSec + ch.durationSec).toFixed(1)}s）\n`;
  ch.lines.forEach((l, i) => {
    doc += `  ${i + 1}. ${l.text}\n`;
  });
  doc += '\n';
}
fs.writeFileSync(path.join(ROOT, 'subtitles', 'narration.zh.txt'), doc, 'utf8');

// 7. 整轨旁白：按帧级时间轴拼接「静音 + 单句」片段（concat 精确无缝，兼容旧版 ffmpeg）
fs.mkdirSync(path.join(ROOT, 'public', 'audio'), {recursive: true});
const segArgs = [];
const segLabels = [];
let segCount = 0;
const pushSilence = (sec) => {
  if (sec <= 0.0005) return;
  segArgs.push('-f', 'lavfi', '-t', sec.toFixed(4), '-i', 'anullsrc=r=48000:cl=stereo');
  segLabels.push(`[${segCount}:a]`);
  segCount++;
};
for (const ch of chapters) {
  let cur = ch.startFrame;
  for (const l of ch.lines) {
    pushSilence((l.startFrame - cur) / fps);
    segArgs.push('-i', path.join(NORM_DIR, `line-${l.tag}.wav`));
    segLabels.push(`[${segCount}:a]`);
    segCount++;
    cur = l.endFrame;
  }
  pushSilence((ch.startFrame + ch.durationFrames - cur) / fps);
}
const filterComplex = `${segLabels.join('')}concat=n=${segCount}:v=0:a=1,loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000[out]`;
const voiceWav = path.join(ROOT, '.cache', 'voice-full.wav');
run('ffmpeg', ['-y', '-v', 'error', ...segArgs, '-filter_complex', filterComplex, '-map', '[out]', '-ar', '48000', '-ac', '2', voiceWav]);
run('ffmpeg', [
  '-y',
  '-v',
  'error',
  '-i',
  voiceWav,
  '-c:a',
  'libmp3lame',
  '-b:a',
  '192k',
  path.join(ROOT, 'public', 'audio', 'voice.mp3'),
]);
// 单句 mp3（供 Remotion 按需逐句播放的备选，保留在 ignored 目录外的 public 下体积很小）
fs.mkdirSync(path.join(ROOT, 'public', 'audio', 'lines'), {recursive: true});
for (const l of globalLines) {
  run('ffmpeg', [
    '-y',
    '-v',
    'error',
    '-i',
    path.join(NORM_DIR, `line-${l.tag}.wav`),
    '-c:a',
    'libmp3lame',
    '-b:a',
    '96k',
    path.join(ROOT, 'public', 'audio', 'lines', `line-${l.tag}.mp3`),
  ]);
}

let chStart = 0;
console.log('\n=== CF-218 时间轴 ===');
for (const ch of chapters) {
  console.log(
    `${ch.index} ${ch.kicker.padEnd(14, ' ')} ${ch.startSec.toFixed(1).padStart(6)}s – ${(ch.startSec + ch.durationSec).toFixed(1).padStart(6)}s  (${ch.durationSec.toFixed(1)}s, ${ch.lines.length} 句)`,
  );
  chStart++;
}
console.log(`总时长：${totalSec.toFixed(2)}s / ${totalFrames} 帧 @ ${fps}fps；字幕 ${cues.length} 条`);
