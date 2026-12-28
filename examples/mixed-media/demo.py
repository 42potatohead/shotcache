"""Generate local synthetic footage and stills, create a pipeline and export it."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from shotcache.engine import export_artifact, run
from shotcache.model import load_project


def main(root: Path):
    root = root.resolve()
    root.mkdir()  # never overwrite an existing demonstration directory
    ffmpeg = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    subprocess.run(ffmpeg + ["-f", "lavfi", "-i", "testsrc2=s=160x240",
                             "-frames:v", "1", "-threads", "1", str(root / "portrait.png")], check=True)
    subprocess.run(ffmpeg + ["-f", "lavfi", "-i", "testsrc2=s=480x270:r=15:d=2",
                             "-c:v", "libx264", "-threads", "1", str(root / "footage.mp4")], check=True)
    spec = {"version": 1, "nodes": {
        "still": {"inputs": {"keyframe": "portrait.png"}, "outputs": {"clip": "still.mp4"},
                  "action": {"type": "ffmpeg.still", "source": {"input": "keyframe"},
                             "width": 320, "height": 180, "fps": 24, "seconds": 2}},
        "footage": {"inputs": {"video": "footage.mp4"}, "outputs": {"clip": "normalized.mp4"},
                    "action": {"type": "ffmpeg.normalize", "source": {"input": "video"},
                               "width": 320, "height": 180, "fps": 24}},
        "film": {"needs": ["still", "footage"], "outputs": {"video": "film.mp4"},
                 "action": {"type": "ffmpeg.concat", "clips": ["still:clip", "footage:clip"]}}}}
    manifest = root / "shotcache.json"

    def build(label):
        manifest.write_text(json.dumps(spec, indent=2) + "\n")
        project = load_project(manifest)
        report = run(project)
        (root / f"{label}.json").write_text(json.dumps(report, indent=2) + "\n")
        if report["status"] != "success":
            raise RuntimeError(report["error"])
        print(label, [(row["node"], row["status"]) for row in report["nodes"]])
        return project

    build("cold")
    build("warm")
    spec["nodes"]["still"]["action"]["seconds"] = 3
    project = build("edited")
    print("Exported:", export_artifact(project, "film:video", root / "film.mp4"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python examples/mixed-media/demo.py NEW_DIRECTORY")
    main(Path(sys.argv[1]))
