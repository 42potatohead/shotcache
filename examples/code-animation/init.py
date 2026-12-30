"""Scaffold a small, editable video-as-code project into a new directory."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

SCENES = {
    "orbit01": {"seed": 1, "color": [104, 169, 230], "orbit": 69, "phase": 0.0},
    "orbit02": {"seed": 2, "color": [103, 199, 164], "orbit": 95, "phase": 1.2},
    "orbit03": {"seed": 3, "color": [209, 135, 122], "orbit": 114, "phase": 2.4},
}


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def runtime() -> dict:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("Install FFmpeg and put it on PATH.")
    executable = Path(ffmpeg).resolve()
    with executable.open("rb") as f:
        binary_hash = hashlib.file_digest(f, "sha256").hexdigest()
    version = subprocess.check_output([str(executable), "-version"], text=True)
    return {
        "ffmpeg": str(executable),
        "ffmpeg_sha256": binary_hash,
        "ffmpeg_version": version,
        "python": sys.version,
    }


def main() -> None:
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != "--refresh-runtime"):
        raise SystemExit("Usage: init.py PROJECT_DIRECTORY [--refresh-runtime]")
    root = Path(sys.argv[1]).resolve()
    if len(sys.argv) == 3:
        if not (root / "shotcache.json").is_file():
            raise SystemExit("Choose an existing scaffolded project.")
        write_json(root / "runtime.json", runtime())
        print("Updated runtime pin; affected clips rebuild on the next run.")
        return
    toolchain = runtime()
    root.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(Path(__file__).with_name("render_shot.py"), root / "render_shot.py")
    write_json(root / "runtime.json", toolchain)
    nodes = {}
    for name, settings in SCENES.items():
        write_json(root / f"{name}.json", settings)
        nodes[name] = {
            "inputs": {
                "renderer": "render_shot.py",
                "settings": f"{name}.json",
                "runtime": "runtime.json",
            },
            "action": {
                "type": "command",
                "argv": [sys.executable, "{input:renderer}", "{input:settings}", "{input:runtime}", "{output:clip}"],
                "timeout": 120,
            },
            "outputs": {"clip": "clip.mp4"},
            "resources": {"cpu": 1},
        }
    nodes["film"] = {
        "needs": list(nodes),
        "action": {"type": "ffmpeg.concat", "clips": [f"{name}:clip" for name in nodes]},
        "outputs": {"video": "film.mp4"},
    }
    write_json(root / "shotcache.json", {"version": 1, "nodes": nodes})
    print(f"Project ready: {root}")


if __name__ == "__main__":
    main()
