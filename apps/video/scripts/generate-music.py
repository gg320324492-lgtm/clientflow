# mypy: ignore-errors
"""CF-217 背景音乐生成器（原创、无版权风险、纯合成）。

设计：
  - D 大调 / B 小调，72 BPM，4 小节循环：Bm9 → Gmaj7 → Dmaj9 → A6/9
  - 三层：柔和 pad（铺底）、轻钢琴拨音（点缀）、低音（稳定感）
  - 无鼓点、无抢耳旋律；整体低音量，结尾 5 秒淡出
  - 先写 .cache/music-raw.wav，再用 ffmpeg loudnorm 到 -27 LUFS 输出 public/audio/music.mp3

用法：python scripts/generate-music.py [--duration 秒]
"""

import json
import math
import os
import subprocess
import sys
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 48000
BPM = 72.0
BEAT = 60.0 / BPM
BAR = BEAT * 4
CHORD_LEN = BAR * 4  # 每 4 小节换一次和弦


def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12.0)


# 每个和弦：bass 音、pad 音、拨音候选（MIDI）
PROGRESSION = [
    {"bass": 35, "pad": [47, 50, 54, 57, 61], "pluck": [59, 62, 66, 69, 73, 71]},  # Bm9
    {"bass": 43, "pad": [43, 47, 50, 54, 57], "pluck": [55, 59, 62, 66, 69, 66]},  # Gmaj7
    {"bass": 38, "pad": [38, 45, 50, 52, 54, 57], "pluck": [50, 57, 61, 64, 66, 69]},  # Dmaj9
    {"bass": 45, "pad": [45, 52, 54, 59, 61], "pluck": [57, 61, 64, 66, 73, 69]},  # A6/9
]


def adsr(n, attack, decay, sustain, release):
    env = np.ones(n, dtype=np.float64) * sustain
    a = min(int(attack * SR), n)
    if a > 0:
        env[:a] = np.linspace(0, 1, a) ** 1.5
    d = min(int(decay * SR), n - a)
    if d > 0:
        env[a : a + d] = np.linspace(1, sustain, d)
    r = min(int(release * SR), n)
    if r > 0:
        env[n - r :] *= np.linspace(1, 0, r) ** 1.5
    return env


def pad_note(freq, dur, detune_cents=4.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = adsr(n, 1.6, 0.5, 0.85, 2.0)
    out_l = np.zeros(n, dtype=np.float64)
    out_r = np.zeros(n, dtype=np.float64)
    for k, (det, pan) in enumerate([(-detune_cents, -0.35), (0.0, 0.0), (detune_cents, 0.35)]):
        f = freq * 2 ** (det / 1200.0)
        phase = 2 * math.pi * f * t + k * 0.7
        tone = (
            np.sin(phase)
            + 0.22 * np.sin(2 * phase) * 0.6
            + 0.07 * np.sin(3 * phase)
            + 0.03 * np.sin(4 * phase)
        )
        # 缓慢呼吸感
        tone *= 0.88 + 0.12 * np.sin(2 * math.pi * (0.07 + 0.02 * k) * t + k)
        out_l += tone * (0.5 - 0.35 * pan)
        out_r += tone * (0.5 + 0.35 * pan)
    return out_l * env, out_r * env


def pluck_note(freq, dur, decay=1.1):
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.exp(-t / decay) * (1 - np.exp(-t / 0.008))
    phase = 2 * math.pi * freq * t
    tone = (
        np.sin(phase)
        + 0.38 * np.sin(2 * phase) * np.exp(-t / 0.45)
        + 0.14 * np.sin(3 * phase) * np.exp(-t / 0.22)
        + 0.05 * np.sin(4 * phase) * np.exp(-t / 0.12)
    )
    return tone * env


def bass_note(freq, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = adsr(n, 0.25, 0.4, 0.8, 0.9)
    phase = 2 * math.pi * freq * t
    tone = np.sin(phase) + 0.16 * np.sin(2 * phase) + 0.04 * np.sin(3 * phase)
    return tone * env


def render(duration):
    total = int(duration * SR)
    left = np.zeros(total, dtype=np.float64)
    right = np.zeros(total, dtype=np.float64)

    rng = np.random.default_rng(217)
    chord_count = int(math.ceil(duration / CHORD_LEN)) + 1
    for ci in range(chord_count):
        ch = PROGRESSION[ci % len(PROGRESSION)]
        c_start = ci * CHORD_LEN
        if c_start >= duration:
            break
        c_len = min(CHORD_LEN + 2.5, duration - c_start)

        # --- Pad 铺底 ---
        for j, m in enumerate(ch["pad"]):
            f = midi(m)
            nl, nr = pad_note(f, c_len)
            # 和弦内音按高音更轻分配音量
            g = 0.055 if j < 2 else 0.042
            s = int(c_start * SR)
            e = min(s + len(nl), total)
            left[s:e] += nl[: e - s] * g
            right[s:e] += nr[: e - s] * g

        # --- Bass 低音：每小节一个根音 ---
        for b in range(4):
            t0 = c_start + b * BAR
            if t0 >= duration:
                break
            note = bass_note(
                midi(ch["bass"] + (12 if b % 2 == 0 else 12)), min(BAR * 0.96, duration - t0)
            )
            s = int(t0 * SR)
            e = min(s + len(note), total)
            left[s:e] += note[: e - s] * 0.085
            right[s:e] += note[: e - s] * 0.085

        # --- 轻钢琴拨音：稀疏点缀（每小节 2–3 个音，随机游走和弦音） ---
        for b in range(4):
            bar_t = c_start + b * BAR
            if bar_t >= duration:
                break
            pattern = [(0, 0), (1.5, 2), (2.5, 3)] if b % 2 == 0 else [(0, 1), (1.0, 2), (3.0, 4)]
            for beat_off, tone_idx in pattern:
                if rng.random() < 0.22:
                    continue
                t0 = bar_t + beat_off * BEAT + rng.uniform(-0.012, 0.012)
                if t0 >= duration:
                    continue
                m = ch["pluck"][(tone_idx + (b % 2)) % len(ch["pluck"])]
                note = pluck_note(
                    midi(m + 12), min(3.2, duration - t0), decay=rng.uniform(0.8, 1.25)
                )
                pan = rng.uniform(-0.5, 0.5)
                vel = rng.uniform(0.085, 0.125) * (0.85 if beat_off not in (0,) else 1.0)
                s = int(max(0, t0) * SR)
                e = min(s + len(note), total)
                left[s:e] += note[: e - s] * vel * (0.5 - 0.4 * pan)
                right[s:e] += note[: e - s] * vel * (0.5 + 0.4 * pan)

    # 极轻的低通暖化：一阶 IIR 近似（仅去掉刺耳高频）
    def warm(x):
        y = np.copy(x)
        # 向量化的简单移动平均（两次）充当低通，成本低且平滑
        k = np.ones(6, dtype=np.float64) / 6.0
        y = np.convolve(x, k, mode="same")
        y = np.convolve(y, np.ones(3, dtype=np.float64) / 3.0, mode="same")
        return y

    left = warm(left)
    right = warm(right)

    # 淡入 2s、淡出 5s
    t = np.arange(total) / SR
    fade_in = np.clip(t / 2.0, 0, 1)
    fade_out = np.clip((duration - t) / 5.0, 0, 1) ** 1.5
    env = fade_in * fade_out
    left *= env
    right *= env

    peak = max(np.max(np.abs(left)), np.max(np.abs(right)), 1e-9)
    # 保留 6 dB 余量，交给 loudnorm 统一响度
    norm = 0.5 / peak
    left *= norm
    right *= norm
    stereo = np.stack([left, right], axis=1)
    return stereo


def main():
    duration = None
    if "--duration" in sys.argv:
        duration = float(sys.argv[sys.argv.index("--duration") + 1])
    if duration is None:
        tl = os.path.join(ROOT, "src", "timeline.json")
        if os.path.exists(tl):
            with open(tl, encoding="utf-8") as fh:
                duration = json.load(fh)["totalSec"]
        else:
            duration = 225.0

    stereo = render(duration)
    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype("<i2")
    cache = os.path.join(ROOT, ".cache")
    os.makedirs(cache, exist_ok=True)
    raw = os.path.join(cache, "music-raw.wav")
    with wave.open(raw, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())

    out_dir = os.path.join(ROOT, "public", "audio")
    os.makedirs(out_dir, exist_ok=True)
    mp3 = os.path.join(out_dir, "music.mp3")
    # 压到 -27 LUFS：比旁白（-16 LUFS）低约 11 LU，安静垫底
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            raw,
            "-af",
            "loudnorm=I=-27:TP=-3:LRA=7",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "160k",
            mp3,
        ],
        check=True,
    )
    print(f"music: {duration:.1f}s -> {mp3}")


if __name__ == "__main__":
    main()
