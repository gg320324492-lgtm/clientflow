# mypy: ignore-errors
"""CF-217 成片校验：ffprobe 元数据 + 抽取关键帧用于人工检查。

用法：python scripts/check-frames.py [成片路径]
默认读取 out/clientflow-cf217.mp4，关键帧写入 keyframes/。
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MP4 = os.path.join(ROOT, "out", "clientflow-cf217.mp4")

# (标签, 秒) —— 覆盖片头 / 定位 / 界面导览 / 收件箱 / 判定复核 / 工作流 / 发送门 / 设置 / 安全 / 片尾
KEYFRAMES = [
    ("01-片头", 5.5),
    ("02-问题与定位", 33.5),
    ("03-界面导览-登录页", 40.5),
    ("04-界面导览-命令面板", 50.0),
    ("05-总览2.0", 57.5),
    ("06-收件箱-筛选", 72.0),
    ("07-线索详情", 84.5),
    ("08-AI三重判断", 95.0),
    ("09-复合路由", 103.5),
    ("10-人工复核", 110.0),
    ("11-工作流编辑器", 122.0),
    ("12-工作流版本", 133.0),
    ("13-fail-closed", 138.5),
    ("14-发送门", 146.0),
    ("15-发送门四检查", 152.0),
    ("16-两种暂停", 163.0),
    ("17-运行详情", 169.5),
    ("18-设置-集成", 179.0),
    ("19-设置-集成详情", 187.0),
    ("20-设置-其余标签页", 191.5),
    ("21-安全宣言", 198.0),
    ("22-安全支柱", 205.0),
    ("23-工程质量", 214.0),
    ("24-收尾闭环", 224.0),
    ("25-演示边界", 231.0),
    ("26-品牌片尾", 237.0),
]


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def main():
    mp4 = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MP4
    if not os.path.exists(mp4):
        raise SystemExit(f"找不到成片：{mp4}")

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
    print(f"时长：{float(fmt['duration']):.2f} s")
    print(
        f"视频：{v['codec_name']} {v['width']}x{v['height']} @ {fps:.2f} fps, {v.get('pix_fmt')}, profile={v.get('profile')}"
    )
    print(
        f"音频：{a['codec_name']} {a.get('sample_rate')} Hz, {a.get('channels')} ch, {a.get('bit_rate')} bps"
    )
    print(f"总码率：{int(fmt['bit_rate']) / 1000:.0f} kbps")

    out_dir = os.path.join(ROOT, "keyframes")
    os.makedirs(out_dir, exist_ok=True)
    print("\n=== 关键帧抽取 ===")
    for label, sec in KEYFRAMES:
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


if __name__ == "__main__":
    main()
