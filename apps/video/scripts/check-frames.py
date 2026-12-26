# mypy: ignore-errors
"""CF-217 / CF-218 成片校验：ffprobe 元数据 + 响度 + 音画同步 + 抽取关键帧。

用法：python scripts/check-frames.py [成片路径]
默认读取 out/clientflow-cf218.mp4，关键帧写入 keyframes/。
关键帧时间点由 src/timeline.json 的章节/旁白句推导，旁白时长变化后无需手改秒数。
"""

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MP4 = os.path.join(ROOT, "out", "clientflow-cf218.mp4")
TIMELINE = os.path.join(ROOT, "src", "timeline.json")

# (标签, 章节 id, 旁白句序号, 句内位置比例) —— 覆盖片头 / 定位 / 界面导览 / 收件箱 / 判定复核 /
# 工作流 / 发送门 / 设置 / 安全 / 片尾
KEYFRAMES = [
    ("01-片头", "ch01", 0, 0.55),
    ("02-问题与定位", "ch02", 1, 0.55),
    ("03-界面导览-登录页", "ch03", 0, 0.55),
    ("04-界面导览-命令面板", "ch03", 1, 0.55),
    ("05-总览2.0", "ch03", 2, 0.55),
    ("06-收件箱-筛选", "ch04", 1, 0.55),
    ("07-线索详情", "ch04", 2, 0.55),
    ("08-AI三重判断", "ch05", 0, 0.55),
    ("09-复合路由", "ch05", 1, 0.55),
    ("10-人工复核", "ch05", 2, 0.55),
    ("11-工作流编辑器", "ch06", 0, 0.55),
    ("12-工作流版本", "ch06", 1, 0.55),
    ("13-fail-closed", "ch06", 2, 0.55),
    ("14-发送门", "ch07", 0, 0.55),
    ("15-发送门四检查", "ch07", 1, 0.55),
    ("16-两种暂停", "ch07", 2, 0.55),
    ("17-运行详情", "ch07", 3, 0.55),
    ("18-设置-集成", "ch08", 0, 0.55),
    ("19-设置-集成详情", "ch08", 1, 0.55),
    ("20-设置-其余标签页", "ch08", 2, 0.55),
    ("21-安全宣言", "ch09", 0, 0.55),
    ("22-安全支柱", "ch09", 1, 0.55),
    ("23-工程质量", "ch09", 2, 0.55),
    ("24-收尾闭环", "ch10", 0, 0.55),
    ("25-演示边界", "ch10", 1, 0.55),
    ("26-品牌片尾", "ch10", 2, 0.55),
]

# 音画同步抽检点：(章节 id, 旁白句序号, 句内位置比例)
SYNC_POINTS = [
    ("ch01", 0, 0.5),
    ("ch03", 1, 0.5),
    ("ch04", 1, 0.5),
    ("ch06", 0, 0.5),
    ("ch07", 1, 0.5),
    ("ch08", 1, 0.5),
    ("ch09", 1, 0.5),
    ("ch10", 2, 0.5),
]


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def probe_duration(path):
    return float(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                path,
            ]
        ).strip()
    )


def strip_punct(text):
    return re.sub(r"[，。；：？！、\s]", "", text)


def main():
    mp4 = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MP4
    if not os.path.exists(mp4):
        raise SystemExit(f"找不到成片：{mp4}")
    with open(TIMELINE, encoding="utf-8") as fh:
        timeline = json.load(fh)
    chapters = {ch["id"]: ch for ch in timeline["chapters"]}

    info = json.loads(
        run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", mp4])
    )
    fmt = info["format"]
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    num, den = v["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    size_mb = os.path.getsize(mp4) / 1024 / 1024
    print("=== ffprobe ===")
    print(f"文件：{mp4}")
    print(f"大小：{size_mb:.2f} MB")
    print(f"时长：{float(fmt['duration']):.2f} s（timeline {timeline['totalSec']:.2f} s）")
    print(
        f"视频：{v['codec_name']} {v['width']}x{v['height']} @ {fps:.2f} fps, {v.get('pix_fmt')}, profile={v.get('profile')}, {float(v['duration']):.2f} s"
    )
    print(
        f"音频：{a['codec_name']} {a.get('sample_rate')} Hz, {a.get('channels')} ch, {a.get('bit_rate')} bps, {float(a['duration']):.2f} s"
    )
    print(f"总码率：{int(fmt['bit_rate']) / 1000:.0f} kbps")

    print("\n=== 音轨时长与响度 ===")
    for name in ("voice.mp3", "music.mp3"):
        p = os.path.join(ROOT, "public", "audio", name)
        if os.path.exists(p):
            print(f"{name}: {probe_duration(p):.2f} s")
    vol = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            mp4,
            "-map",
            "0:a:0",
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    ).stderr
    for line in vol.splitlines():
        if "mean_volume" in line or "max_volume" in line:
            print(line.split("]")[-1].strip())
    loud = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", mp4, "-map", "0:a:0", "-af", "ebur128", "-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    summary = loud[loud.rfind("Summary:") :] if "Summary:" in loud else ""
    for line in summary.splitlines():
        if "I:" in line or "LRA:" in line:
            print(line.strip())

    print("\n=== 音画同步抽检（字幕 == 旁白 == 章节）===")
    sync_ok = True
    for ch_id, line_idx, frac in SYNC_POINTS:
        ch = chapters[ch_id]
        line = ch["lines"][line_idx]
        t = line["startSec"] + (line["endSec"] - line["startSec"]) * frac
        cue = next((c for c in timeline["cues"] if c["startSec"] <= t < c["endSec"]), None)
        chapter_at = next(
            c for c in timeline["chapters"] if c["startSec"] <= t < c["startSec"] + c["durationSec"]
        )
        ok = (
            cue is not None
            and chapter_at["id"] == ch_id
            and cue["chapterId"] == ch_id
            and strip_punct(cue["text"]) in strip_punct(line["text"])
        )
        sync_ok = sync_ok and ok
        print(
            f"[{'PASS' if ok else 'FAIL'}] {t:7.2f}s · {chapter_at['index']} {chapter_at['kicker']} · "
            f"旁白：{line['text']} · 字幕：{cue['text'] if cue else '（无）'}"
        )
    print(f"同步抽检：{'全部通过' if sync_ok else '存在不一致'}")

    out_dir = os.path.join(ROOT, "keyframes")
    os.makedirs(out_dir, exist_ok=True)
    print("\n=== 关键帧抽取 ===")
    for label, ch_id, line_idx, frac in KEYFRAMES:
        line = chapters[ch_id]["lines"][line_idx]
        sec = line["startSec"] + (line["endSec"] - line["startSec"]) * frac
        out = os.path.join(out_dir, f"kf-{label}.jpg")
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{sec:.2f}",
                "-i",
                mp4,
                "-frames:v",
                "1",
                "-q:v",
                "2",
                out,
            ],
            check=True,
        )
        print(f"{label} @ {sec:.1f}s -> {os.path.relpath(out, ROOT)}")
    print(f"共 {len(KEYFRAMES)} 张关键帧。")
    if not sync_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
