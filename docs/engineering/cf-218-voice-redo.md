# CF-218 · 用微软神经女声「晓晓 Xiaoxiao」重做 CF-217 视频配音并重渲染成片

- **Status:** Delivered（2026-12-26）
- **Issue:** [#537](https://github.com/gg320324492-lgtm/clientflow/issues/537)
- **PR:** [#538](https://github.com/gg320324492-lgtm/clientflow/pull/538)
- **关联文档：** [cf-217-product-video.md](cf-217-product-video.md)（第 10 节「配音升级（CF-218）」含 29 句文案润色记录）
- **视频工程：** [`apps/video/`](../../apps/video/)
- **新成片：** `deliverables/cf-218-clientflow-product-video/ClientFlow-product-intro-cf218.mp4`（本地交付目录，不入库）
- **旧成片：** `deliverables/cf-217-clientflow-product-video/ClientFlow-product-intro-cf217.mp4`（保留，未删除）

## 1. 背景

CF-217 成片（#535 / #536）的旁白由 Windows System.Speech 的 `Microsoft Huihui Desktop` 合成，owner 反馈「配音太机械、太电子音、不通顺」。根因是老式拼接合成音断句平直、缺少自然停顿与语气。owner 在三个候选音色中选定微软神经女声 **zh-CN-XiaoxiaoNeural（晓晓）**（试听页 `http://127.0.0.1:3425/a/jt7rollqkipawkflkqkbwzbkpi/`，试听片段为 `rate=-6%`）。

## 2. 改动清单

| 文件 | 改动 |
|------|------|
| `apps/video/scripts/tts-edge.py` | 新增。读取 `narration.json`，用 edge-tts 逐句合成 mp3 到 `.cache/voice-edge/line-<chapter>-<index>.mp3`；默认 `voice=zh-CN-XiaoxiaoNeural`、`rate=-6%`、`pitch=+0Hz`（可被 `narration.json` 或 `--voice/--rate/--pitch` 覆盖）；支持 `--force`；按「文本 + 音色 + 语速 + 音高」哈希做缓存清单；失败重试 4 次（1.5s/3s/6s 退避）并给出清晰报错；缺少依赖时提示安装命令 |
| `apps/video/scripts/narration.json` | `voice` 改为 `zh-CN-XiaoxiaoNeural`，新增 `rate: "-4%"`、`pitch: "+0Hz"`；29 句旁白逐句润色（25 句改写、4 句保留）；新增 `gapLongThreshold: 28`、`gapLongExtraSec: 0.14`，`gapSec` 调为 `0.22` |
| `apps/video/scripts/tts.ps1` | 改为转发 `tts-edge.py` 的薄封装（UTF-8 BOM），标注「已由 tts-edge.py 取代」，不再保留两套实现；CF-220 已删除该无调用方的转发封装，统一使用 `tts-edge.py` |
| `apps/video/scripts/build-audio.mjs` | 调用 `tts-edge.py`；读取 `.cache/voice-edge/*.mp3`；每句先裁掉 Edge TTS 首尾静音留白（保留 0.05s / 0.10s）再做 `highpass + loudnorm`；句间停顿按句长微调（长句后多 0.14s）；时间轴、字幕、整轨旁白逻辑不变，全部由真实音频时长驱动 |
| `apps/video/scripts/check-frames.py` | 关键帧时间点改为从 `src/timeline.json` 的章节/旁白句推导（不再写死秒数）；新增音轨时长、`volumedetect`、`ebur128` 与 8 个时间点的「字幕 == 旁白 == 章节」同步抽检；默认成片改为 `out/clientflow-cf218.mp4` |
| `apps/video/scripts/generate-music.py` | 未改逻辑；按新 `timeline.json` 时长（256.30s）重铺 `music.mp3`（−27 LUFS） |
| `apps/video/package.json` | `render` 输出改为 `out/clientflow-cf218.mp4`；新增 `tts` 脚本 |
| `apps/video/README.md` | 更新音色、edge-tts 安装方式（项目外目录）、复现命令、已知限制 |
| `apps/video/public/audio/voice.mp3` · `music.mp3` | 重新生成（旁白 −16.3 LUFS / 垫乐 −27.4 LUFS） |
| `apps/video/src/timeline.json` | 重新生成：256.30s / 7,689 帧 / 51 条字幕 |
| `apps/video/subtitles/clientflow-cf217.zh.srt` · `narration.zh.txt` | 重新生成（51 条字幕、29 句文稿） |
| `apps/video/keyframes/kf-*.jpg` | 从新成片重新抽取 26 张关键帧 |
| `docs/engineering/cf-217-product-video.md` | 顶部加 CF-218 更新提示；新增第 10 节「配音升级（CF-218）」与「文案润色记录（原文 → 润色后）」 |
| `docs/engineering/cf-218-voice-redo.md` | 本文件 |
| `docs/engineering/issue-index.csv` · `.md` | 新增 CF-218（#537，completed）；Totals：completed 170→171、Issues 173→174、CF-117…218 |

## 3. 音色与语速

- **音色：** `zh-CN-XiaoxiaoNeural`（微软 Azure 神经女声，温暖播报感）。
- **语速：** 试听页为 `-6%`；润色后 29 句在 `-6%` 下实测约 4 分 26 秒，略超 3:50–4:20 的成片目标，因此 `narration.json` 将 `rate` 微调为 **`-4%`**（仅比试听快 2%，听感基本一致），并配合「裁首尾静音 + 按句长微调停顿」把成片控制在 **4:16.3**。`tts-edge.py` 的默认值仍为 `-6%`，可用 `--rate` 覆盖。
- **音高：** `+0Hz`。
- **响度：** 单句 `highpass=f=70,loudnorm=I=-17:TP=-1.5:LRA=9`；整轨 `loudnorm=I=-16:TP=-1.5:LRA=9`；实测 `voice.mp3` −16.3 LUFS、`music.mp3` −27.4 LUFS，人声比垫乐高约 11 LU；按 Remotion 音量（旁白 1.0、音乐 0.95）模拟混音约 −16.1 LUFS。

## 4. 文案润色

29 句全部逐句复核：**25 句改写、4 句保留**（`ch07-04`、`ch08-02`、`ch08-03`、`ch10-03` 原句已足够口语化）。主要手法：

- 长句拆短，单句 ≤ 28 个非标点字；连续问句各自断开；
- 补必要逗号 / 句号，把分号、冒号改为更自然的句读；
- 去掉「工作台的」「顶栏」「快速」「并」「而」等书面冗余，把「能否」「何时」「不可修改」「做出结论」等改成更口语的表达；
- 保留专业含义与关键词：CRM、AI 线索运营层、Webhook、复合路由、人工复核队列、注册表、失败即关闭、通信许可策略、发送门、抑制名单、退订令牌、审计账本、CSRF、租户隔离、DSR 等。

逐句「原文 → 润色后 → 改动要点」见 [cf-217-product-video.md 第 10.3 节](cf-217-product-video.md#103-文案润色记录原文--润色后)。

## 5. 新时间轴（10 章 / 29 句 / 51 条字幕）

| # | 章节 | 时间码 | 时长 | 旁白句数 |
|---|------|--------|------|----------|
| 01 | 片头 | 00:00.00 – 00:16.23 | 16.2s | 2 |
| 02 | 问题与定位 | 00:16.23 – 00:38.50 | 22.3s | 2 |
| 03 | 全站界面导览 | 00:38.50 – 01:03.80 | 25.3s | 3 |
| 04 | 线索入站与收件箱 | 01:03.80 – 01:33.23 | 29.4s | 3 |
| 05 | AI 资格判定与人工复核 | 01:33.23 – 01:59.97 | 26.7s | 3 |
| 06 | 自动化工作流编辑器 | 01:59.97 – 02:29.57 | 29.6s | 3 |
| 07 | 通信许可、发送门与抑制 | 02:29.57 – 03:02.10 | 32.5s | 4 |
| 08 | 集成与设置 | 03:02.10 – 03:24.47 | 22.4s | 3 |
| 09 | 安全与质量 | 03:24.47 – 03:52.03 | 27.6s | 3 |
| 10 | 收尾 | 03:52.03 – 04:16.30 | 24.3s | 3 |

## 6. 复现命令

```powershell
cd apps/video
pnpm install --ignore-workspace

# edge-tts 装在项目外目录（不写入根 pnpm workspace）
pip install --target E:/labcairn-local/tmp/edge-tts-lib edge-tts
$env:PYTHONPATH = "E:/labcairn-local/tmp/edge-tts-lib"

# 1) 晓晓神经语音逐句合成 + 裁静音/响度归一 + 时间轴 + SRT + 旁白文稿 + 整轨人声
node scripts/build-audio.mjs --force-tts

# 2) 原创背景音乐（读取 src/timeline.json 的新时长）
python scripts/generate-music.py

# 3) 成片渲染（1920×1080 @ 30fps，H.264 CRF 21 + AAC，并发 10）
$env:REMOTION_BROWSER="C:/Program Files/Google/Chrome/Application/chrome.exe"
pnpm render            # → out/clientflow-cf218.mp4

# 4) ffprobe + 响度 + 音画同步抽检 + 26 张关键帧
python scripts/check-frames.py
```

## 7. 验证结果（2026-12-26 实测）

### 7.1 ffprobe 与响度

| 项目 | 结果 |
|------|------|
| 成片 | `E:\ClientFlow\deliverables\cf-218-clientflow-product-video\ClientFlow-product-intro-cf218.mp4`（与 `apps/video/out/clientflow-cf218.mp4` 相同） |
| 大小 | 60,788,135 字节（57.97 MiB / 60.8 MB） |
| 时长 | 256.32 秒（4 分 16 秒）· 7,689 帧 @ 30fps（timeline 256.30s） |
| 视频流 | H.264（High profile）· 1920×1080 · 30.00 fps · yuvj420p · 256.30s |
| 音频流 | AAC · 48000 Hz · 双声道 · 317,375 bps · 256.32s |
| 总码率 | 1897 kbps |
| 音轨时长 | `voice.mp3` 256.32s · `music.mp3` 256.34s · 成片 256.32s（三轨一致） |
| 响度 | 旁白 −16.3 LUFS · 垫乐 −27.4 LUFS · 成片 −16.1 LUFS（LRA 2.1 LU）；`volumedetect` mean_volume −19.1 dB、max_volume −2.7 dB（非静音） |

### 7.2 抽帧检查（26 张，人工核查 8 张代表帧）

`python scripts/check-frames.py` 按 `src/timeline.json` 重新抽取 26 张 1080p 关键帧到 `apps/video/keyframes/`。人工核查：

| 关键帧 | 时间 | 画面要点 | 核查结论 |
|--------|------|----------|----------|
| `kf-01-片头.jpg` | 00:05.0 | CF 标识 + ClientFlow 字标 + 定位语 + 首句字幕 | 中文无乱码，字幕清晰，无溢出 |
| `kf-04-界面导览-命令面板.jpg` | 00:50.3 | 总览截图 + 侧栏 / Ctrl+K / 主题语言高亮框 + 命令面板放大截图 | 高亮框与标签不越界，字幕位于安全区 |
| `kf-06-收件箱-筛选.jpg` | 01:15.8 | 筛选栏截图 + 六维标签 + Select / 日历放大卡 | 弹层裁切准确，字幕不遮画面文字 |
| `kf-11-工作流编辑器.jpg` | 02:07.4 | 编辑器真实截图 + 9 节点网格 + 点阵画布连线动画 | 节点文字完整，字幕清晰 |
| `kf-19-设置-集成详情.jpg` | 03:12.1 | CRM / 邮件 / Webhook 卡片 + 能力标签 + 投递记录截图 | 卡片与截图无重叠溢出，字幕完整 |
| `kf-22-安全支柱.jpg` | 03:36.4 | 四张支柱卡（CSRF / 租户隔离 / DSR / 审计账本） | 暗色主题对比足够，字幕不遮矩阵与记录行 |
| `kf-24-收尾闭环.jpg` | 03:57.1 | 七步闭环 + 可追溯 / 可解释 / 可恢复三卡 | 构图居中，字幕清晰 |
| `kf-26-品牌片尾.jpg` | 04:10.4 | CF 标识 + ClientFlow + 定位语 + 代码 / 演示 / 说明书胶囊 | 文字无截断，字幕正常 |

### 7.3 音画同步抽检（8 个时间点全部 PASS）

`check-frames.py` 用 `src/timeline.json` 校验「字幕文本 == 该时刻旁白句 == 画面章节」：

| 时间 | 章节 | 旁白句 | 该时刻字幕 | 结果 |
|------|------|--------|------------|------|
| 4.68s | 01 片头 | 在 CRM 之上，有一层 AI 线索运营层，决定线索能不能变成机会。 | 在 CRM 之上，有一层 AI 线索运营层 | PASS |
| 49.80s | 03 全站界面导览 | 侧栏按运营、自动化、系统分组。按 Ctrl 加 K 呼出命令面板，跳转页面、切换主题和语言。 | 侧栏按运营、自动化、系统分组。按 Ctrl 加 K 呼出命令面板 | PASS |
| 75.27s | 04 线索入站与收件箱 | 筛选栏支持六个维度：关键词、来源、资格状态、生命周期、负责人、日期区间。下拉和日历都能用键盘操作。 | 筛选栏支持六个维度：关键词、来源、资格状态、生命周期、负责人 | PASS |
| 126.80s | 06 自动化工作流编辑器 | 自动化由可视化工作流驱动。九种节点都经过注册表批准，从字段校验到 CRM 写入、发送邮件，都能在画布上拖拽连线。 | 从字段校验到 CRM 写入、发送邮件，都能在画布上拖拽连线。 | PASS |
| 159.68s | 07 通信许可、发送门与抑制 | 策略版本不可修改。时间窗、频率限制、抑制名单、退订令牌，共同组成发送门。 | 策略版本不可修改。时间窗、频率限制、抑制名单、退订令牌 | PASS |
| 191.62s | 08 集成与设置 | CRM、邮件连接和 Webhook 端点，都提供一次性密钥、自测、轮换、撤销和投递记录。 | CRM、邮件连接和 Webhook 端点，都提供一次性密钥 | PASS |
| 215.78s | 09 安全与质量 | CSRF 双提交令牌保护写操作，租户隔离经过真实路由验证。数据主体请求支持导出和擦除，关键动作写入审计账本。 | CSRF 双提交令牌保护写操作，租户隔离经过真实路由验证。 | PASS |
| 250.07s | 10 收尾 | 欢迎查看代码、文档和界面说明书。让线索运营，成为一门可审计的学问。 | 欢迎查看代码、文档和界面说明书。让线索运营 | PASS |

### 7.4 渲染与校验命令

```powershell
cd apps/video
$env:REMOTION_BROWSER="C:/Program Files/Google/Chrome/Application/chrome.exe"
pnpm render            # 并发 10，实测约 14 分钟（853s）→ out/clientflow-cf218.mp4
python scripts/check-frames.py
```

> 说明：成片画面与截图素材未改动，片尾落版仍保留原片「CF-217 · 2026」字样；本次只替换配音、润色旁白并重渲染。

## 8. 交付物与保留项

- 新成片：`E:\ClientFlow\deliverables\cf-218-clientflow-product-video\ClientFlow-product-intro-cf218.mp4`（不入库）。
- 旧成片：`E:\ClientFlow\deliverables\cf-217-clientflow-product-video\ClientFlow-product-intro-cf217.mp4`（保留）。
- PR 只包含源码、脚本、文档、字幕文案、关键帧与音频轨（`voice.mp3` / `music.mp3`），不包含成片 MP4。

## 9. 未做项 / 已知限制

- 字幕仍按标点与字数比例分配句内时间，未做逐字对齐。
- 未改动任何章节画面组件与截图素材；画面与旁白句的对齐仍由 `timeline.json` 的 `lineStart` 驱动。
- `edge-tts` 需要联网访问 Edge 端点；离线环境需预装依赖并复用 `.cache/voice-edge/` 缓存。
