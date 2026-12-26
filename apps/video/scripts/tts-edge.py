# mypy: ignore-errors
"""CF-218 中文旁白生成脚本（edge-tts，微软神经女声 zh-CN-XiaoxiaoNeural）。

读取 scripts/narration.json，逐句合成 mp3 到 .cache/voice-edge/line-<chapter>-<index>.mp3。
默认音色/语速/音高取自 narration.json（voice / rate / pitch），可用命令行覆盖。

用法：
  python scripts/tts-edge.py [--force] [--voice zh-CN-XiaoxiaoNeural] [--rate -6%] [--pitch +0Hz]
                             [--narration scripts/narration.json] [--out-dir .cache/voice-edge]

依赖：edge-tts（不写入根 pnpm workspace，安装到项目外目录即可）：
  pip install --target E:/labcairn-local/tmp/edge-tts-lib edge-tts
  set PYTHONPATH=E:/labcairn-local/tmp/edge-tts-lib
  python scripts/tts-edge.py --force
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from contextlib import suppress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_NARRATION = os.path.join(ROOT, "scripts", "narration.json")
DEFAULT_OUT_DIR = os.path.join(ROOT, ".cache", "voice-edge")
MANIFEST_NAME = "manifest.json"
MAX_ATTEMPTS = 4
RETRY_BASE_SEC = 1.5


def load_edge_tts():
    try:
        import edge_tts  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "缺少 edge-tts 依赖。请先安装到项目外目录（不要写入根 pnpm workspace）：\n"
            "  pip install --target E:/labcairn-local/tmp/edge-tts-lib edge-tts\n"
            "  set PYTHONPATH=E:/labcairn-local/tmp/edge-tts-lib\n"
            "然后重新运行本脚本。\n"
            f"原始错误：{exc}"
        ) from exc
    return edge_tts


def line_key(text, voice, rate, pitch):
    payload = json.dumps(
        {"text": text, "voice": voice, "rate": rate, "pitch": pitch},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_manifest(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _valid_mp3(path):
    return os.path.exists(path) and os.path.getsize(path) >= 1024


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save_manifest(path, manifest):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, path)


async def synth_line(edge_tts, text, voice, rate, pitch, out_path):
    last_error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        tmp_path = f"{out_path}.part"
        try:
            with suppress(OSError):
                os.remove(tmp_path)
            communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
            await communicate.save(tmp_path)
            if not await asyncio.to_thread(_valid_mp3, tmp_path):
                raise RuntimeError("Edge TTS 返回了空音频")
            await asyncio.to_thread(os.replace, tmp_path, out_path)
            return
        except Exception as exc:  # noqa: BLE001 - 网络/端点错误统一重试
            last_error = exc
            with suppress(OSError):
                os.remove(tmp_path)
            if attempt < MAX_ATTEMPTS:
                delay = RETRY_BASE_SEC * (2 ** (attempt - 1))
                print(
                    f"  第 {attempt} 次合成失败（{exc}），{delay:.1f}s 后重试…",
                    file=sys.stderr,
                )
                await asyncio.sleep(delay)
    raise RuntimeError(
        f"合成失败（已重试 {MAX_ATTEMPTS} 次）：voice={voice} rate={rate} pitch={pitch}\n"
        f"文本：{text}\n最后错误：{last_error}"
    ) from last_error


async def run(args):
    edge_tts = load_edge_tts()
    narration_path = args.narration
    if not os.path.isabs(narration_path):
        narration_path = os.path.join(ROOT, narration_path)
    out_dir = args.out_dir
    if not os.path.isabs(out_dir):
        out_dir = os.path.join(ROOT, out_dir)
    os.makedirs(out_dir, exist_ok=True)

    narration = await asyncio.to_thread(_read_json, narration_path)

    voice = args.voice or narration.get("voice") or "zh-CN-XiaoxiaoNeural"
    rate = args.rate or narration.get("rate") or "-6%"
    pitch = args.pitch or narration.get("pitch") or "+0Hz"

    manifest_path = os.path.join(out_dir, MANIFEST_NAME)
    manifest = load_manifest(manifest_path)
    made = 0
    skipped = 0
    total = 0

    print(f"TTS：voice={voice} rate={rate} pitch={pitch}")
    print(f"输入：{narration_path}")
    print(f"输出：{out_dir}")

    for ch in narration["chapters"]:
        for idx, text in enumerate(ch["lines"], start=1):
            total += 1
            name = f"line-{ch['id']}-{idx:02d}.mp3"
            out_path = os.path.join(out_dir, name)
            key = line_key(text, voice, rate, pitch)
            cached = manifest.get(name, {}).get("key") == key
            if not args.force and cached and await asyncio.to_thread(os.path.exists, out_path):
                skipped += 1
                continue
            print(f"tts: {name} ({len(text)} 字)")
            await synth_line(edge_tts, text, voice, rate, pitch, out_path)
            manifest[name] = {
                "key": key,
                "voice": voice,
                "rate": rate,
                "pitch": pitch,
                "text": text,
            }
            await asyncio.to_thread(save_manifest, manifest_path, manifest)
            made += 1
            await asyncio.sleep(0.15)

    await asyncio.to_thread(save_manifest, manifest_path, manifest)
    print(f"TTS 完成：共 {total} 句，新生成 {made} 句，复用 {skipped} 句 → {out_dir}")


def main():
    parser = argparse.ArgumentParser(description="ClientFlow 中文旁白合成（edge-tts）")
    parser.add_argument("--narration", default=DEFAULT_NARRATION, help="旁白脚本 JSON 路径")
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="输出目录")
    parser.add_argument("--force", action="store_true", help="忽略缓存，强制重新合成")
    parser.add_argument("--voice", default=None, help="覆盖 narration.json 的 voice")
    parser.add_argument("--rate", default=None, help="覆盖 narration.json 的 rate，如 -6%%")
    parser.add_argument("--pitch", default=None, help="覆盖 narration.json 的 pitch，如 +0Hz")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        raise SystemExit("已取消") from None
    except Exception as exc:  # noqa: BLE001
        print(f"TTS 失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
