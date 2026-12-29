from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from shotcache.engine import run
from shotcache.model import ShotCacheError, load_project


def write_wave(path: Path, rate: int, frames: int):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(b"\0\0" * frames)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg/ffprobe")
class NarrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        write_wave(self.root / "a.wav", 8000, 800)
        write_wave(self.root / "b.wav", 16000, 3200)
        (self.root / "copy.py").write_text("import shutil,sys; shutil.copyfile(sys.argv[1],sys.argv[2])")
        nodes = {}
        for label in ("a", "b"):
            nodes[label] = {
                "inputs": {"clip": f"{label}.wav", "script": "copy.py"},
                "outputs": {"audio": "copy.wav"},
                "action": {"type": "command", "argv": [
                    sys.executable, "{input:script}", "{input:clip}", "{output:audio}"]}}
        nodes["narration"] = {
            "needs": ["a", "b"], "outputs": {"audio": "combined.wav"},
            "action": {"type": "ffmpeg.concat-audio", "clips": ["a:audio", "b:audio"], "sample_rate": 16000}}
        nodes["film"] = {
            "outputs": {"video": "film.mp4"},
            "action": {"type": "ffmpeg.color", "color": "#348cb4", "width": 64, "height": 64, "fps": 24, "seconds": 1}}
        nodes["final"] = {
            "needs": ["narration", "film"], "outputs": {"video": "final.mp4"},
            "action": {"type": "ffmpeg.narrate", "video": {"dependency": "film:video"},
                       "audio": {"dependency": "narration:audio"}, "duration": "video"}}
        self.spec = {"version": 1, "nodes": nodes}

    def project(self):
        p = self.root / "shotcache.json"
        p.write_text(json.dumps(self.spec))
        return load_project(p)

    def test_audio_concat_normalizes_and_mux_pads_to_video(self):
        p = self.project()
        result = run(p, allow_commands=True)
        self.assertEqual(result["status"], "success", result)
        rows = {n["node"]: n for n in result["nodes"]}
        audio = self.root / rows["narration"]["outputs"]["audio"]
        with wave.open(str(audio), "rb") as stream:
            self.assertEqual(stream.getnchannels(), 1)
            self.assertEqual(stream.getframerate(), 16000)
            self.assertEqual(stream.getnframes(), 4800)
        final = self.root / rows["final"]["outputs"]["video"]
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(final)],
                               capture_output=True, text=True, check=True)
        streams = {s["codec_type"]: s for s in json.loads(probe.stdout)["streams"]}
        self.assertEqual(set(streams), {"video", "audio"})
        self.assertAlmostEqual(float(streams["video"]["duration"]), 1, delta=0.05)
        self.assertAlmostEqual(float(streams["audio"]["duration"]), 1, delta=0.1)
        self.assertTrue(all(n["status"] == "HIT" for n in run(p, allow_commands=True)["nodes"]))
        write_wave(self.root / "b.wav", 16000, 4800)
        edited = run(p, allow_commands=True)
        self.assertEqual(edited["status"], "success")
        self.assertEqual({n["node"] for n in edited["nodes"] if n["status"] == "BUILT"},
                         {"b", "narration", "final"})

    def test_validate_narration_sources(self):
        self.spec["nodes"]["final"]["action"]["audio"] = {"dependency": "film:video"}
        with self.assertRaisesRegex(ShotCacheError, "narration audio"):
            self.project()
        self.spec["nodes"]["final"]["action"]["audio"] = {"dependency": "narration:audio"}
        self.spec["nodes"]["narration"]["action"]["clips"] = ["a:audio", "film:video"]
        self.spec["nodes"]["narration"]["needs"].append("film")
        with self.assertRaisesRegex(ShotCacheError, "audio concat inputs"):
            self.project()
