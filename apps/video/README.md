# ClientFlow 产品介绍视频（CF-217 / CF-218 · Remotion）

用 **Remotion**（React 声明式视频）制作的 ClientFlow 完整产品介绍片：10 个章节、约 4 分 16 秒、1920×1080 @ 30fps，含中文旁白（微软神经女声 **zh-CN-XiaoxiaoNeural / 晓晓**）、同步烧录字幕与原创背景音乐。

- 工程说明与分镜表：[docs/engineering/cf-217-product-video.md](../../docs/engineering/cf-217-product-video.md)
- 配音升级记录（CF-218）：[docs/engineering/cf-218-voice-redo.md](../../docs/engineering/cf-218-voice-redo.md)
- 字幕：[subtitles/clientflow-cf217.zh.srt](subtitles/clientflow-cf217.zh.srt)
- 旁白脚本文稿：[subtitles/narration.zh.txt](subtitles/narration.zh.txt)
- 成片输出：`deliverables/cf-218-clientflow-product-video/ClientFlow-product-intro-cf218.mp4`（仓库根目录，另见文档「交付物」；CF-217 旧成片保留在 `deliverables/cf-217-clientflow-product-video/`）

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
│  ├─ narration.json        旁白脚本（单一事实来源：voice / rate / pitch / gap / 29 句文案）
│  ├─ tts-edge.py           edge-tts 神经语音合成（zh-CN-XiaoxiaoNeural，逐句 mp3 → .cache/voice-edge/）
│  ├─ tts.ps1               旧版 System.Speech 入口，已改为转发 tts-edge.py 的薄封装
│  ├─ build-audio.mjs       TTS → 裁静音/响度归一 → 时间轴 → SRT → 整轨旁白
│  ├─ generate-music.py     原创背景音乐合成（numpy，无版权风险）
│  └─ check-frames.py       成片抽帧、ffprobe、响度与音画同步校验
├─ public/
│  ├─ shots/                30 张真实界面截图（来自界面说明书）
│  ├─ fonts/                Inter Regular / Medium / Bold
│  └─ audio/                voice.mp3 · music.mp3（可复现生成）
├─ subtitles/               SRT 与旁白文稿
└─ keyframes/               成片关键帧截图（验收留档）
```

## 环境要求

- Node.js ≥ 22、pnpm 9（本项目独立于根 pnpm workspace，安装时加 `--ignore-workspace`）
- Python 3.10+，`numpy`
- `edge-tts`（**不写入根 pnpm workspace**，安装到项目外目录；需要联网访问 Edge 端点）
- `ffmpeg` / `ffprobe` 在 PATH 中
- Chrome / Edge（Remotion 渲染浏览器；默认使用 Remotion 自带 Chrome Headless Shell，也可用环境变量指定）

### 安装 edge-tts（项目外目录，可复现）

```powershell
# 推荐：装到 E 盘固定目录，避免在 C 盘留下依赖
pip install --target E:/labcairn-local/tmp/edge-tts-lib edge-tts
$env:PYTHONPATH = "E:/labcairn-local/tmp/edge-tts-lib"
python -c "import edge_tts; print(edge_tts.__version__)"
```

也可以用 `pipx install edge-tts` 或 `uvx --from edge-tts edge-tts`；Windows 离线环境请提前把 `edge-tts` 及其依赖预装到 E 盘目录，并在运行前设置 `PYTHONPATH`。`tts-edge.py` 在缺少依赖时会给出上述安装提示。

## 复现步骤

```powershell
# 1. 安装依赖（独立安装，不写入根 workspace）
cd apps/video
pnpm install --ignore-workspace

# 2. 生成旁白 + 时间轴 + 字幕（首次会逐句调用 edge-tts 合成 29 句）
#    --force-tts 强制重录；改动 narration.json 后需重跑（脚本按文本/音色/语速自动判断缓存）
$env:PYTHONPATH = "E:/labcairn-local/tmp/edge-tts-lib"
node scripts/build-audio.mjs --force-tts
#    也可单独合成：python scripts/tts-edge.py --force [--voice ...] [--rate -4%] [--pitch +0Hz]

# 3. 生成原创背景音乐（读取 src/timeline.json 的总时长，输出 -27 LUFS 垫乐）
python scripts/generate-music.py

# 4. 预览（Remotion Studio）
pnpm studio

# 5. 渲染成片（1920×1080 · 30fps · H.264 + AAC）
$env:REMOTION_BROWSER="C:/Program Files/Google/Chrome/Application/chrome.exe"
pnpm render
#   输出：apps/video/out/clientflow-cf218.mp4
#   并发数在 remotion.config.ts 中设为 10（8–10 并发约 17 分钟渲染整片）

# 6. 校验（ffprobe + 响度 + 音画同步抽检 + 26 张关键帧）
python scripts/check-frames.py
```

把成片复制到交付目录：

```powershell
Copy-Item apps/video/out/clientflow-cf218.mp4 deliverables/cf-218-clientflow-product-video/ClientFlow-product-intro-cf218.mp4
```

## 设计说明

- **视觉语言**：shadcn 中性黑白，亮/暗章节交替；Inter 字体（拉丁与数字）+ 微软雅黑（中文）；克制的入场、连线生长、数字滚动与标注框。
- **真实界面**：30 张截图来自 `E:\labcairn-local\tmp\manual\shots\`（main @ 2e5a314 实景）；Remotion 中用圆角浏览器框、局部裁切、放大与高亮标注呈现。
- **旁白**：`scripts/narration.json` 中逐句中文文本（29 句，CF-218 已逐句润色），经 `tts-edge.py` 用微软神经女声 `zh-CN-XiaoxiaoNeural`（语速 `-4%`、音高 `+0Hz`）合成；`build-audio.mjs` 裁掉每句首尾静音留白、做 `highpass + loudnorm` 归一，再用 `ffprobe` 读取每句真实时长，按帧计算章节与字幕时间轴，保证配音、字幕、画面同源同步。
- **节奏**：句间停顿 `gapSec=0.22s`，超过 28 字的句子后额外加 `0.14s`（`gapLongThreshold` / `gapLongExtraSec`），长句后留更长气口。
- **字幕**：由同一份脚本按标点切分为 51 条（每条 ≤ 26 个非标点字），时间按字数比例分配到每句旁白内；同时输出 SRT 与画面烧录字幕（底部半透明深色条，白字对比度 > 13:1）。
- **音乐**：`generate-music.py` 用 numpy 合成 D 大调 / 72 BPM 的柔和 pad + 轻拨音 + 低音，循环进行 Bm9 → Gmaj7 → Dmaj9 → A6/9，`ffmpeg loudnorm` 压到 −27 LUFS（旁白约 −16 LUFS），首尾淡入淡出。
- **字体离线**：Inter 三个字重从 `apps/web/public/fonts/` 复制到 `public/fonts/`，不依赖外网。

## 已知限制

- 中文旁白依赖 `edge-tts` 联网访问微软 Edge 端点；离线环境需预装 `edge-tts` 并缓存 `.cache/voice-edge/` 下的 29 句 mp3 后才能重跑 `build-audio.mjs --skip-tts`。
- 字幕按标点与字数比例分配时间，未做逐字对齐；在极长从句内可能有 ±0.2s 的节奏误差。
- 截图来自既有演示数据（2 条线索、1 条工作流），复核队列为当前数据的空态；复核表单与发送门等交互画面为按真实产品语义重绘的动画示意。
- 本目录独立于根 pnpm workspace，不参与根 `pnpm -r build/lint/test`，也不影响 CI 的 9 项必需检查。
