"""Model-free ComfyUI -> FFmpeg integration and acknowledged-job recovery smoke test.

Runs one original synthetic image job on a trusted numeric loopback server.
A child exits just after writing the acknowledged prompt ID; the ordinary
ShotCache CLI must collect it without replacement submission.
"""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

from shotcache.actions import NoRedirect
from shotcache.model import load_project

INTERRUPT = """
import os, sys
from pathlib import Path
from shotcache.model import load_project
from shotcache.engine import run
from shotcache.storage import Cache
original = Cache.mark_pending
def mark(self, key, node_id, client_id, prompt_id=None, **kwargs):
    original(self, key, node_id, client_id, prompt_id, **kwargs)
    if prompt_id:
        os._exit(73)
Cache.mark_pending = mark
run(load_project(Path(sys.argv[1])), ["keyframe"], allow_comfyui=True)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new local demo directory")
    parser.add_argument("--endpoint", default="http://127.0.0.1:8188/api")
    parser.add_argument("--require-gpu", action="store_true",
                        help="require a GPU primary device and ComfyUI --gpu-only configuration")
    args = parser.parse_args()

    endpoint = urlsplit(args.endpoint)
    if (endpoint.scheme != "http" or endpoint.hostname not in {"127.0.0.1", "::1"}
            or endpoint.port is None or endpoint.username or endpoint.password
            or endpoint.path not in ("", "/", "/api", "/api/") or endpoint.query or endpoint.fragment):
        parser.error("endpoint must be a numeric loopback HTTP origin with a port, optionally ending in /api")
    base = args.endpoint.rstrip("/")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(base + "/system_stats", timeout=10) as response:
        stats = json.load(response)
    device = stats["devices"][0]["type"]
    gpu_intermediates = "--gpu-only" in stats["system"].get("argv", [])
    if args.require_gpu and (device not in {"cuda", "mps", "xpu"} or not gpu_intermediates):
        parser.error("GPU validation requires ComfyUI on a GPU with --gpu-only")
    runtime = ("model-free-smoke:" + str(stats["system"].get("comfyui_version", "unknown"))
               + ":" + str(stats["system"].get("pytorch_version", "unknown")) + ":" + device
               + (":gpu-intermediates" if gpu_intermediates else ":default-intermediates"))
    from shotcache import __version__
    print("ShotCache:", __version__, "Server:", runtime, flush=True)

    def history_ids():
        with opener.open(base + "/history?max_items=100", timeout=10) as response:
            return set(json.load(response))

    initial_history = history_ids()

    root = args.directory.resolve()
    root.mkdir()  # do not disturb any existing project
    prefix = "shotcache_smoke_" + uuid.uuid4().hex
    workflow = {
        "1": {"class_type": "EmptyImage", "inputs": {
            "width": 64, "height": 64, "batch_size": 1, "color": 0x35B9A0}},
        "2": {"class_type": "ImageScale", "inputs": {
            "image": ["1", 0], "upscale_method": "bilinear", "width": 96,
            "height": 64, "crop": "disabled"}},
        "9": {"class_type": "SaveImage", "inputs": {
            "images": ["2", 0], "filename_prefix": prefix}},
    }
    (root / "workflow.json").write_text(json.dumps(workflow, indent=2))
    manifest = root / "shotcache.json"
    manifest.write_text(json.dumps({"version": 1, "nodes": {
        "keyframe": {"inputs": {"workflow": "workflow.json"},
                     "outputs": {"image": "keyframe.png"},
                     "action": {"type": "comfyui", "endpoint": base, "workflow": "workflow",
                                "output_node": "9", "runtime": runtime, "timeout": 60,
                                "bindings": [{"node": "1", "input": "color", "value": 0x35B9A0}]}},
        "filler": {"outputs": {"video": "filler.mp4"},
                   "action": {"type": "ffmpeg.color", "color": "#153248",
                              "width": 96, "height": 64, "fps": 12, "seconds": 1}},
        "film": {"needs": ["keyframe"], "outputs": {"video": "film.mp4"},
                 "action": {"type": "ffmpeg.still", "source": {"dependency": "keyframe:image"},
                            "width": 96, "height": 64, "fps": 12, "seconds": 1}},
    }}, indent=2))
    load_project(manifest)  # strict validation before the child submits the job

    crash = subprocess.run([sys.executable, "-c", INTERRUPT, str(manifest)], check=False)
    if crash.returncode != 73:
        raise RuntimeError(f"Child did not reach acknowledged marker (exit {crash.returncode}); inspect the server")
    marker = root / ".shotcache/pending/keyframe.json"
    pending = json.loads(marker.read_text())
    prompt = pending["prompt_id"]
    if not prompt:
        raise RuntimeError("No acknowledged prompt ID")
    print("Interrupted after prompt acknowledgment:", prompt, flush=True)

    diagnostic = [sys.executable, "-m", "shotcache", "pending", "-f", str(manifest),
                  "--check-server", "--json"]
    for _ in range(30):
        rows = json.loads(subprocess.check_output(diagnostic, text=True))
        if any(r.get("prompt_id") == prompt and r.get("remote") in {"queued", "running", "completed"} for r in rows):
            break
        time.sleep(1)
    else:
        raise RuntimeError("Pending inspector did not locate the acknowledged job")
    observed = next(r["remote"] for r in rows if r.get("prompt_id") == prompt)

    command = [sys.executable, "-m", "shotcache", "run", "-f", str(manifest),
               "film", "filler", "--allow-comfyui", "--json", "--jobs", "2"]
    def checked_run(extra: list[str]) -> dict:
        result = subprocess.run(command + extra, capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    recovered = checked_run(["--resume-pending", "keyframe"])
    warm = checked_run([])
    def statuses(report):
        return {n["node"]: n["status"] for n in report["nodes"]}

    if marker.exists() or statuses(recovered) != {"keyframe": "BUILT", "film": "BUILT", "filler": "BUILT"}:
        raise RuntimeError("Recovery did not build the expected artifacts and clear its receipt")
    if statuses(warm) != {"keyframe": "HIT", "film": "HIT", "filler": "HIT"}:
        raise RuntimeError("The second run did not reuse both cached artifacts")

    recovered_history = history_ids() - initial_history
    if recovered_history != {prompt}:
        raise RuntimeError("Recovery and warm run did not preserve exactly one acknowledged history entry")
    keyframe = next(n for n in recovered["nodes"] if n["node"] == "keyframe")
    png = root / keyframe["outputs"]["image"]
    with png.open("rb") as image:
        header = image.read(24)
    if header[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", header[16:24]) != (96, 64):
        raise RuntimeError("Recovered output is not the expected 96x64 PNG")
    output = root / "film.mp4"
    subprocess.run([sys.executable, "-m", "shotcache", "export", "-f", str(manifest),
                    "film:video", str(output)], check=True)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)],
                           capture_output=True, text=True, check=True)
    stream = json.loads(probe.stdout)["streams"][0]
    if (stream["width"], stream["height"], int(stream["nb_frames"])) != (96, 64, 12):
        raise RuntimeError("Exported film shape or frame count is incorrect")
    # Change the literal binding, not the shared workflow. Only the image and
    # its dependent film should rebuild; independent filler must remain a hit.
    spec = json.loads(manifest.read_text())
    spec["nodes"]["keyframe"]["action"]["bindings"][0]["value"] = 0xD57546
    manifest.write_text(json.dumps(spec, indent=2))
    edited = checked_run([])
    if statuses(edited) != {"keyframe": "BUILT", "film": "BUILT", "filler": "HIT"}:
        raise RuntimeError("Binding edit did not selectively rebuild the expected stages")
    edited_keyframe = next(n for n in edited["nodes"] if n["node"] == "keyframe")
    if edited_keyframe["hashes"]["image"] == keyframe["hashes"]["image"]:
        raise RuntimeError("Binding edit did not change image content")
    edited_history = history_ids() - initial_history
    if len(edited_history) != 2 or prompt not in edited_history:
        raise RuntimeError("Binding edit should add exactly one subsequent history entry")

    report = {"shotcache_version": __version__, "device_type": device, "gpu_intermediates": gpu_intermediates,
              "runtime": runtime, "acknowledged_prompt": prompt,
              "pending_diagnostic": observed, "jobs": 2,
              "recovered": statuses(recovered), "warm": statuses(warm), "edited": statuses(edited),
              "recovery_history_entries": len(recovered_history),
              "only_acknowledged_prompt": recovered_history == {prompt},
              "total_new_history_entries": len(edited_history),
              "video_frames": 12, "video_width": 96, "video_height": 64}
    (root / "smoke-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
