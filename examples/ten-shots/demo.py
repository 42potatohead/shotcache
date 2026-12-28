"""Generate and exercise a 10-shot synthetic project in a new writable directory."""
from __future__ import annotations
import json
import shutil
import subprocess
import sys
from pathlib import Path

COLORS = ["#16354a", "#31536c", "#416f73", "#528985", "#75aa8e", "#c8bd94", "#ce996c",
          "#bf6d52", "#944c47", "#5b3958"]


def manifest():
    nodes = {
        f"shot{i:02}": {
            "action": {"type": "ffmpeg.color", "color": color, "width": 320, "height": 180, "fps": 12, "seconds": .5},
            "outputs": {"clip": "clip.mp4"},
        } for i, color in enumerate(COLORS, 1)
    }
    nodes["gate"] = {
        "action": {"type": "command", "argv": [sys.executable, "{input:script}", "{input:gate}", "{output:marker}"]},
        "inputs": {"script": "check.py", "gate": "gate.txt"},
        "needs": list(nodes),
        "outputs": {"marker": "ready.txt"},
    }
    nodes["assemble"] = {
        "action": {"type": "ffmpeg.concat", "clips": [f"shot{i:02}:clip" for i in range(1, 11)]},
        "needs": [f"shot{i:02}" for i in range(1, 11)] + ["gate"],
        "outputs": {"video": "film.mp4"},
    }
    return {"version": 1, "nodes": nodes}


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python demo.py NEW_DIRECTORY")
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(Path(__file__).with_name("check.py"), root / "check.py")
    gate = root / "gate.txt"
    gate.write_text("ready\n", encoding="utf-8")
    recipe = manifest()
    path = root / "shotcache.json"

    def write():
        path.write_text(json.dumps(recipe, indent=2) + "\n", encoding="utf-8")

    def execute(label, expected, expected_built, expected_hits, expected_failed=0):
        proc = subprocess.run([sys.executable, "-m", "shotcache", "run", "-f", str(path), "--allow-commands", "--json"],
                              text=True, capture_output=True)
        if proc.returncode != expected:
            raise RuntimeError(proc.stderr or proc.stdout)
        report = json.loads(proc.stdout)
        rows = report["nodes"]
        counts = {status: sum(row["status"] == status for row in rows) for status in ("BUILT", "HIT", "FAILED")}
        assert (counts["BUILT"], counts["HIT"], counts["FAILED"]) == (expected_built, expected_hits, expected_failed), report
        (root / f"{label}.json").write_text(proc.stdout, encoding="utf-8")
        print(f"{label}: {counts['BUILT']} built, {counts['HIT']} hits, {counts['FAILED']} failed, "
              f"{report['elapsed_seconds']:.3f}s")
        return report

    write()
    execute("01-cold", 0, 12, 0)
    execute("02-warm", 0, 0, 12)
    recipe["nodes"]["shot04"]["action"]["color"] = "#ff8040"
    write()
    execute("03-edit-shot04", 0, 3, 9)
    recipe["nodes"]["shot07"]["action"]["color"] = "#44aaff"
    gate.write_text("fail\n", encoding="utf-8")
    write()
    execute("04-failed", 1, 1, 9, 1)
    gate.write_text("ready\n", encoding="utf-8")
    report = execute("05-resume", 0, 2, 10)
    video = next(row["outputs"]["video"] for row in report["nodes"] if row["node"] == "assemble")
    shutil.copyfile(root / video, root / "film.mp4")
    print(f"Demo video: {root / 'film.mp4'}")


if __name__ == "__main__":
    main()
