"""A packaged, model-free demonstration using only trusted built-in media actions."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .engine import export_artifact, run
from .model import ShotCacheError, load_project, require
from .reporting import html_report
from .storage import unsafe_link

# The original synthetic ten-shot palette from examples/ten-shots/demo.py.
# This packaged variant intentionally needs no arbitrary command action.
_COLORS = ("#16354a", "#31536c", "#416f73", "#528985", "#75aa8e", "#c8bd94",
           "#ce996c", "#bf6d52", "#944c47", "#5b3958")


def _manifest(*, edited: bool = False) -> dict:
    colors = list(_COLORS)
    if edited:
        colors[3] = "#ff8040"
    nodes: dict[str, Any] = {
        f"shot{i:02}": {
            "action": {"type": "ffmpeg.color", "color": color, "width": 320,
                       "height": 180, "fps": 12, "seconds": 0.5},
            "outputs": {"clip": "clip.mp4"},
        } for i, color in enumerate(colors, 1)
    }
    nodes["assemble"] = {
        "needs": list(nodes),
        "action": {"type": "ffmpeg.concat", "clips": [f"{node}:clip" for node in nodes]},
        "outputs": {"video": "film.mp4"},
    }
    return {"version": 1, "nodes": nodes}


def _write_text(path: Path, content: str) -> None:
    # All public demo results are new files, not modifications to existing paths.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


def _write_json(path: Path, content: dict) -> None:
    _write_text(path, json.dumps(content, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def _prepare_destination(destination: Path) -> Path:
    try:
        parent = destination.parent.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ShotCacheError("Demo destination parent must exist and be a directory.") from exc
    require(parent.is_dir(), "Demo destination parent must exist and be a directory.")
    root = parent / destination.name
    require(not root.exists() and not unsafe_link(root),
            "Demo destination already exists; choose a new directory.")
    missing = []
    for tool in ("ffmpeg", "ffprobe"):
        resolved = shutil.which(tool)
        if resolved is None or Path(resolved).resolve().suffix.lower() in {".bat", ".cmd"}:
            missing.append(tool)
    require(not missing, "Demo requires FFmpeg and ffprobe on PATH; missing: "
            + ", ".join(missing) + ". Install FFmpeg and try again.")
    try:
        # An atomic exclusive mkdir also catches a destination created after
        # validation, including a directory symlink or a dangling symlink.
        root.mkdir()
    except FileExistsError as exc:
        raise ShotCacheError("Demo destination already exists; choose a new directory.") from exc
    return root


def run_demo(destination: Path) -> dict:
    """Run real cold, warm and edited synthetic builds in a fresh directory."""
    root = _prepare_destination(destination)
    original = root / "initial.json"
    current = root / "shotcache.json"
    _write_json(original, _manifest())
    rounds = []

    def phase(label: str, manifest: Path, expected: tuple[int, int]) -> dict:
        # No trusted-command flags, ComfyUI opt-ins or shell execution.
        report = run(load_project(manifest))
        report_name = f"{len(rounds) + 1:02}-{label}.json"
        _write_json(root / report_name, report)
        counts = {status.lower(): sum(row["status"] == status for row in report["nodes"])
                  for status in ("BUILT", "HIT", "FAILED")}
        rounds.append({"phase": label, **counts, "elapsed_seconds": report["elapsed_seconds"],
                       "report": report_name})
        if report["status"] == "interrupted":
            raise KeyboardInterrupt
        require(report["status"] == "success",
                f"Demo {label} build failed: {report.get('error', 'unknown error')}. "
                f"Check FFmpeg's H.264 support; diagnostic report: {root / report_name}")
        require((counts["built"], counts["hit"], counts["failed"]) == (*expected, 0),
                f"Demo {label} had unexpected cache results; inspect {root / report_name}.")
        return report

    phase("cold", original, (11, 0))
    phase("warm", original, (0, 11))
    _write_json(current, _manifest(edited=True))
    edited = phase("edited", current, (2, 9))

    # Copy only a verified final artifact via the existing no-overwrite export.
    export_artifact(load_project(current), "assemble:video", root / "film.mp4")
    _write_text(root / "report.html", html_report(edited) + "\n")
    summary = {
        "schema": 1,
        "status": "success",
        "rounds": rounds,
        "files": {"initial_manifest": original.name, "manifest": current.name,
                  "video": "film.mp4", "html_report": "report.html", "summary": "demo-summary.json"},
    }
    _write_json(root / "demo-summary.json", summary)
    return summary
