"""Real synthetic FFmpeg builds followed by a non-destructive retention review."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="a new, non-existing demo directory")
    root = parser.parse_args().directory.resolve()
    root.mkdir()
    manifest = root / "shotcache.json"
    recipe = {"version": 1, "nodes": {"shot": {
        "action": {"type": "ffmpeg.color", "color": "#173d5a", "width": 160, "height": 90,
                   "fps": 12, "seconds": 0.5}, "outputs": {"clip": "shot.mp4"}}}}

    def write_manifest() -> None:
        manifest.write_text(json.dumps(recipe, indent=2), encoding="utf-8")

    def shotcache(verb: str, *args: str):
        process = subprocess.run([sys.executable, "-m", "shotcache", verb, "-f", str(manifest), *args],
                                 check=True, capture_output=True, text=True, encoding="utf-8")
        return json.loads(process.stdout)

    for color in ("#173d5a", "#e87d47", "#539b6b"):
        recipe["nodes"]["shot"]["action"]["color"] = color
        write_manifest()
        shotcache("run", "--json")
    # Revert to the first recipe. Keep its verified object even though the
    # third recipe was the last run; only the middle historical one is unreferenced.
    recipe["nodes"]["shot"]["action"]["color"] = "#173d5a"
    write_manifest()
    cache = root / ".shotcache"
    stage = cache / "staging" / "stage-demo1234"
    stage.mkdir()
    (stage / "partial.tmp").write_bytes(b"synthetic interrupted stage")
    then = time.time() - 45 * 86400
    # Simulate old modification times only within newly generated demo data.
    for group in (cache / "objects", stage):
        for entry in [*group.rglob("*"), group]:
            os.utime(entry, (then, then))
    result = shotcache("retention-plan", "--json")
    (root / "retention-plan.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    assert result["advisory_only"] and not result["blockers"]
    assert sum(row["status"] == "keep" for row in result["objects"]) == 2
    assert sum(row["status"] == "review" for row in result["objects"]) == 1
    assert result["staging"][0]["status"] == "review"
    assert len(list((cache / "objects").iterdir())) == 3 and stage.exists()
    print(f"Three real FFmpeg artifacts and synthetic old stage preserved. "
          f"{result['review_bytes']:,} logical bytes flagged for review.")
    print(root / "retention-plan.json")


if __name__ == "__main__":
    main()
