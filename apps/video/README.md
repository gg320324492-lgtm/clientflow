# ClientFlow 产品介绍视频（CF-217 · Remotion）

用 **Remotion**（React 声明式视频）制作的 ClientFlow 完整产品介绍片：10 个章节、约 4 分钟、1920×1080 @ 30fps，含中文旁白、同步烧录字幕与原创背景音乐。

- 工程说明与分镜表：[docs/engineering/cf-217-product-video.md](../../docs/engineering/cf-217-product-video.md)
- 字幕：[subtitles/clientflow-cf217.zh.srt](subtitles/clientflow-cf217.zh.srt)
- 旁白脚本文稿：[subtitles/narration.zh.txt](subtitles/narration.zh.txt)
- 成片输出：`deliverables/cf-217-clientflow-product-video/ClientFlow-product-intro-cf217.mp4`（仓库根目录，另见文档「交付物」）

## 目录结构

```
apps/video/
├─ src/
│  ├─ index.ts              入口（registerRoot）
│  ├─ Root.tsx              Composition：ProductIntro（1920×1080 · 30fps）
│  ├─ ProductVideo.tsx      章节编排、字体加载、人声/音乐音轨、全局字幕
│  ├─ timeline.ts           时间轴类型与辅助函数
│  ├─ timeline.json         由旁白音频实际时长生成（帧级）
│  ├─ theme.ts              亮/暗双主题令牌与缓动工具
│  ├─ components/           ui.tsx（截图/浏览器框/标注框/外壳）· Subtitles.tsx
│  └─ chapters/             Ch01Intro … Ch10Outro 共 10 个章节组件
├─ scripts/
│  ├─ narration.json        旁白脚本（单一事实来源）
│  ├─ tts.ps1               Windows System.Speech 中文 TTS（Microsoft Huihui Desktop）
│  ├─ build-audio.mjs       TTS → 时间轴 → SRT → 整轨旁白
│  ├─ generate-music.py     原创背景音乐合成（numpy，无版权风险）
│  └─ check-frames.py       成片抽帧与 ffprobe 校验
├─ public/
│  ├─ shots/                30 张真实界面截图（来自界面说明书）
│  ├─ fonts/                Inter Regular / Medium / Bold
│  └─ audio/                voice.mp3 · music.mp3（可复现生成）
├─ subtitles/               SRT 与旁白文稿
└─ keyframes/               成片关键帧截图（验收留档）
```

## 环境要求

- Node.js ≥ 22、pnpm 9（本项目独立于根 pnpm workspace，安装时加 `--ignore-workspace`）
- Windows 10/11（旁白使用系统自带 `Microsoft Huihui Desktop` 中文语音）
- Python 3.10+，`numpy`
- `ffmpeg` / `ffprobe` 在 PATH 中
- Chrome / Edge（Remotion 渲染浏览器；默认使用 Remotion 自带 Chrome Headless Shell，也可用环境变量指定）

## 复现步骤

```powershell
# 1. 安装依赖（独立安装，不写入根 workspace）
cd apps/video
pnpm install --ignore-workspace

# 2. 生成旁白 + 时间轴 + 字幕（首次会逐句调用 Windows 中文 TTS）
#    --force-tts 强制重录；改动 narration.json 后需重跑
node scripts/build-audio.mjs --force-tts

# 3. 生成原创背景音乐（读取 src/timeline.json 的总时长，输出 -27 LUFS 垫乐）
python scripts/generate-music.py

# 4. 预览（Remotion Studio）
pnpm studio

# 5. 渲染成片（1920×1080 · 30fps · H.264 + AAC）
pnpm render
#   输出：apps/video/out/clientflow-cf217.mp4
#   可指定本机浏览器：
$env:REMOTION_BROWSER="C:/Program Files/Google/Chrome/Application/chrome.exe"; pnpm render

# 6. 抽帧验证（ffprobe + 8 张关键帧）
python scripts/check-frames.py
```

把成片复制到交付目录：

```powershell
Copy-Item apps/video/out/clientflow-cf217.mp4 deliverables/cf-217-clientflow-product-video/ClientFlow-product-intro-cf217.mp4
```

## 设计说明

- **视觉语言**：shadcn 中性黑白，亮/暗章节交替；Inter 字体（拉丁与数字）+ 微软雅黑（中文）；克制的入场、连线生长、数字滚动与标注框。
- **真实界面**：30 张截图来自 `E:\labcairn-local\tmp\manual\shots\`（main @ 2e5a314 实景）；Remotion 中用圆角浏览器框、局部裁切、放大与高亮标注呈现。
- **旁白**：`scripts/narration.json` 中逐句中文文本，经 `tts.ps1` 用 `Microsoft Huihui Desktop`（语速 +2）合成；`build-audio.mjs` 用 `ffprobe` 读取每句真实时长，按帧计算章节与字幕时间轴，保证配音、字幕、画面同源同步。
- **字幕**：由同一份脚本按标点切分为 54 条（每条 ≤ 26 字），时间按字数比例分配到每句旁白内；同时输出 SRT 与画面烧录字幕（底部半透明深色条，白字对比度 > 13:1）。
- **音乐**：`generate-music.py` 用 numpy 合成 D 大调 / 72 BPM 的柔和 pad + 轻拨音 + 低音，循环进行 Bm9 → Gmaj7 → Dmaj9 → A6/9，`ffmpeg loudnorm` 压到 −27 LUFS（旁白约 −16 LUFS），首尾淡入淡出。
- **字体离线**：Inter 三个字重从 `apps/web/public/fonts/` 复制到 `public/fonts/`，不依赖外网。

## 已知限制

- 中文旁白依赖 Windows 自带 `Microsoft Huihui Desktop` 语音；非 Windows 环境需替换 TTS 引擎后重跑 `build-audio.mjs`。
- 字幕按标点与字数比例分配时间，未做逐字对齐；在极长从句内可能有 ±0.2s 的节奏误差。
- 截图来自既有演示数据（2 条线索、1 条工作流），复核队列为当前数据的空态；复核表单与发送门等交互画面为按真实产品语义重绘的动画示意。
- 本目录独立于根 pnpm workspace，不参与根 `pnpm -r build/lint/test`，也不影响 CI 的 9 项必需检查。
