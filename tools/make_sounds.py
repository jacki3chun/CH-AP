"""Synthesizes the mod's trap sounds into mod/CloneHeroAP/Sounds (embedded in the DLL). All generated here, so
they're ours to ship under the project's license. Deterministic: the same files every run.

    fart1..4.wav    short farts for the Fart Drums trap (one per note hit)
    silly.wav       a loopable kazoo tune with boings, for the Silly Song trap
    cheer.wav       a crowd's applause and cheers, for the Applause filler item
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

RATE = 22050
OUT = Path(__file__).resolve().parent.parent / "mod" / "CloneHeroAP" / "Sounds"


def lowpass(samples: list[float], cutoff: float) -> list[float]:
    a = 1 - math.exp(-2 * math.pi * cutoff / RATE)
    y, out = 0.0, []
    for x in samples:
        y += a * (x - y)
        out.append(y)
    return out


def write(name: str, samples: list[float], peak: float = 0.8) -> None:
    top = max(1e-9, max(abs(s) for s in samples))
    data = b"".join(struct.pack("<h", int(max(-1, min(1, s / top * peak)) * 32767)) for s in samples)
    with wave.open(str(OUT / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data)


def fart(rng: random.Random, seconds: float, pitch: float) -> list[float]:
    n = int(seconds * RATE)
    phase, f, out = 0.0, pitch, []
    for i in range(n):
        t = i / n
        # wandering pitch that sags at the end: the "flutter"
        f += rng.uniform(-6, 6)
        f = max(pitch * 0.55, min(pitch * 1.5, f + (pitch * (1 - 0.35 * t) - f) * 0.02))
        phase = (phase + f / RATE) % 1.0
        pulse = 1.0 if phase < 0.28 else -0.35  # buzzy lip-like pulse
        noise = rng.uniform(-1, 1) * (0.5 + 0.5 * pulse)
        env = min(1.0, i / (0.012 * RATE)) * (1 - t) ** 1.6 * (0.75 + 0.25 * math.sin(2 * math.pi * 23 * i / RATE))
        out.append((0.75 * pulse + 0.45 * noise) * env)
    return lowpass(lowpass(out, 900), 1400)


def kazoo(freq: float, seconds: float) -> list[float]:
    n = int(seconds * RATE)
    phase, out = 0.0, []
    for i in range(n):
        vib = 1 + 0.012 * math.sin(2 * math.pi * 6 * i / RATE)
        phase = (phase + freq * vib / RATE) % 1.0
        saw = 2 * phase - 1
        buzz = math.tanh(3 * saw)  # kazoo rasp
        env = min(1.0, i / (0.015 * RATE), (n - i) / (0.03 * RATE))
        out.append(buzz * env)
    return lowpass(out, 2600)


def boing(seconds: float) -> list[float]:
    n = int(seconds * RATE)
    phase, out = 0.0, []
    for i in range(n):
        t = i / n
        f = 180 + 520 * (1 - t) ** 3 + 60 * math.sin(2 * math.pi * 9 * i / RATE)
        phase += f / RATE
        out.append(math.sin(2 * math.pi * phase) * (1 - t) ** 2 * min(1.0, i / 60))
    return out


def silly(rng: random.Random) -> list[float]:
    beat = 60 / 150
    total = int(16 * beat * RATE)  # 4 bars of 4/4: loops cleanly (every sound ends inside the loop)
    mix = [0.0] * total

    def add(sound: list[float], at_beat: float, gain: float) -> None:
        start = int(at_beat * beat * RATE)
        for i, s in enumerate(sound):
            if start + i < total:
                mix[start + i] += s * gain

    # An original bouncy tune (scale degrees in C major, in beats)
    scale = {1: 261.6, 2: 293.7, 3: 329.6, 4: 349.2, 5: 392.0, 6: 440.0, 7: 493.9, 8: 523.3}
    tune = [(1, 0, 0.5), (1, 0.5, 0.5), (5, 1, 1), (3, 2, 0.5), (4, 2.5, 0.5), (5, 3, 1),
            (6, 4, 0.5), (5, 4.5, 0.5), (4, 5, 0.5), (3, 5.5, 0.5), (2, 6, 1.5),
            (1, 8, 0.5), (1, 8.5, 0.5), (5, 9, 1), (8, 10, 0.5), (7, 10.5, 0.5), (6, 11, 1),
            (5, 12, 0.5), (3, 12.5, 0.5), (2, 13, 0.5), (3, 13.5, 0.5), (1, 14, 1.4)]
    for degree, at, length in tune:
        add(kazoo(scale[degree], length * beat * 0.92), at, 0.55)

    # oom-pah bass on every beat
    for b in range(16):
        add(kazoo((130.8 if b % 2 == 0 else 98.0), beat * 0.35), b, 0.35)

    add(boing(beat * 1.6), 7, 0.5)
    add(fart(rng, beat * 0.9, 95), 15, 0.9)
    return mix


def cheer(rng: random.Random, seconds: float = 3.6) -> list[float]:
    """A crowd clapping and cheering: many short claps (bursts of bright noise) that swell and fade, a low crowd
    roar under them, and a few whoops (rising whistles)."""
    n = int(seconds * RATE)
    mix = [0.0] * n

    def swell(t: float) -> float:  # 0..1 over the sound: quick rise, long fade
        return min(1.0, t / 0.12) * (1 - t) ** 1.3

    # Claps: each a few ms of noise, bright (high-passed below), placed more densely where the swell is high
    clap = int(0.012 * RATE)
    for _ in range(int(seconds * 260)):
        start = rng.randrange(n - clap)
        if rng.random() > swell(start / n):
            continue
        gain = rng.uniform(0.35, 1.0)
        for i in range(clap):
            mix[start + i] += rng.uniform(-1, 1) * gain * (1 - i / clap) ** 2

    bright = [x - y for x, y in zip(mix, lowpass(mix, 700))]
    roar = lowpass(lowpass([rng.uniform(-1, 1) for _ in range(n)], 900), 600)
    out = [c + 1.6 * r * swell(i / n) for i, (c, r) in enumerate(zip(lowpass(bright, 5000), roar))]

    # Whoops: rising then falling whistles at random moments
    for _ in range(4):
        start, length = rng.randrange(int(0.05 * n), int(0.5 * n)), rng.uniform(0.35, 0.6)
        base, phase = rng.uniform(650, 900), 0.0
        m = int(length * RATE)
        for i in range(min(m, n - start)):
            t = i / m
            phase += base * (1 + 0.45 * math.sin(math.pi * t)) / RATE
            env = math.sin(math.pi * t) ** 2
            out[start + i] += 0.12 * env * math.sin(2 * math.pi * phase) * (1 + 0.3 * rng.uniform(-1, 1))

    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(0xC10E)

    for i, (seconds, pitch) in enumerate([(0.22, 120), (0.3, 95), (0.18, 150), (0.38, 80)], 1):
        write(f"fart{i}.wav", fart(rng, seconds, pitch))

    write("silly.wav", silly(rng), peak=0.7)
    write("cheer.wav", cheer(rng), peak=0.75)
    print(f"Wrote sounds to {OUT}")


if __name__ == "__main__":
    main()
