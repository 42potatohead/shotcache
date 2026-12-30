"""Small, deterministic code-driven renderer; emits a silent MP4 via FFmpeg."""
from __future__ import annotations

import json
import math
import random
import subprocess
import sys
from pathlib import Path

WIDTH, HEIGHT, FPS, FRAMES = 320, 180, 12, 24


def disc(frame: bytearray, cx: int, cy: int, radius: int, color: tuple[int, int, int]) -> None:
    """Paint a clipped filled circle in a packed RGB frame."""
    for y in range(max(0, cy - radius), min(HEIGHT, cy + radius + 1)):
        half = math.isqrt(radius * radius - (y - cy) ** 2)
        left, right = max(0, cx - half), min(WIDTH, cx + half + 1)
        if right > left:
            start = 3 * (y * WIDTH + left)
            frame[start : start + 3 * (right - left)] = bytes(color) * (right - left)


def frames(settings: dict) -> bytes:
    # Fixed seed, stable geometry, no external assets or model downloads.
    rng = random.Random(settings["seed"])
    bg = bytearray(bytes((9, 15, 25)) * WIDTH * HEIGHT)
    for _ in range(80):
        x, y = rng.randrange(WIDTH), rng.randrange(HEIGHT)
        shade = rng.randrange(70, 180)
        disc(bg, x, y, 1, (shade, shade, min(shade + 35, 255)))

    color = tuple(settings["color"])
    orbit = settings["orbit"]
    phase = settings["phase"]
    cx, cy = 160, 90
    for angle in range(0, 360, 3):
        a = math.radians(angle)
        disc(bg, round(cx + orbit * math.cos(a)), round(cy + orbit * 0.46 * math.sin(a)), 1, (57, 85, 112))

    result = bytearray()
    for i in range(FRAMES):
        frame = bg.copy()
        theta = phase + 2 * math.pi * i / FRAMES
        x = round(cx + orbit * math.cos(theta))
        y = round(cy + orbit * 0.46 * math.sin(theta))
        disc(frame, cx, cy, 18, (207, 158, 80))
        disc(frame, cx - 4, cy - 5, 12, (255, 211, 128))
        disc(frame, x, y, 8, color)
        disc(frame, x - 2, y - 2, 3, (225, 234, 242))
        result.extend(frame)
    return bytes(result)


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit("Usage: render_shot.py SETTINGS_JSON RUNTIME_JSON OUTPUT_MP4")
    settings = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    # The runtime file declares the exact FFmpeg executable selected by init.py.
    runtime = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    subprocess.run(
        [
            runtime["ffmpeg"], "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", str(FPS),
            "-i", "pipe:0", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-threads", "1", "-movflags", "+faststart", sys.argv[3],
        ],
        input=frames(settings),
        check=True,
    )


if __name__ == "__main__":
    main()
