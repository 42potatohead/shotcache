from __future__ import annotations

import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from shotcache.engine import plan, run
from shotcache.model import ShotCacheError, load_project


class PiperTest(unittest.TestCase):
    def setUp(self):
        import copy
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "text.txt").write_text("First shot", encoding="utf-8")
        (self.root / "other.txt").write_text("Second shot", encoding="utf-8")
        (self.root / "voice.onnx").write_bytes(b"fixture-model")
        (self.root / "voice.onnx.json").write_text('{"phoneme_type":"espeak"}')
        action = {"type": "piper.tts", "text": "words", "model": "voice", "config": "config",
                  "runtime": "piper-fixture", "speaker": 0, "length_scale": 1.2, "timeout": 30}
        node = {"inputs": {"words": "text.txt", "voice": "voice.onnx", "config": "voice.onnx.json"},
                "outputs": {"audio": "narration.wav"}, "action": action}
        second = copy.deepcopy(node)
        second["inputs"]["words"] = "other.txt"
        self.spec = {"version": 1, "nodes": {"a": node, "b": second}}
        mock = patch("shotcache.actions.executable", return_value=Path(sys.executable))
        mock.start()
        self.addCleanup(mock.stop)

    def project(self):
        manifest = self.root / "shotcache.json"
        manifest.write_text(json.dumps(self.spec))
        return load_project(manifest)

    def synthesize(self, argv, *, cwd, timeout):
        def arg(name):
            return argv[argv.index(name) + 1]
        self.assertEqual(timeout, 30)
        self.assertEqual(arg("--speaker"), "0")
        self.assertEqual(arg("--length-scale"), "1.2")
        self.assertEqual(Path(arg("--model")).read_bytes(), b"fixture-model")
        self.assertEqual(json.loads(Path(arg("--config")).read_bytes())["phoneme_type"], "espeak")
        text = Path(arg("--input-file")).read_bytes()
        self.assertNotIn(text.decode(), argv)
        with wave.open(arg("--output-file"), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(text + b"\x00" * (len(text) % 2))

    def test_voiceovers_cache_per_shot_and_pin_model_config(self):
        p = self.project()
        with patch("shotcache.actions.local_process", side_effect=self.synthesize) as mock:
            self.assertEqual([n["status"] for n in plan(p)], ["BUILD", "BUILD"])
            with self.assertRaisesRegex(ShotCacheError, "allow-commands"):
                run(p)
            mock.assert_not_called()
            first = run(p, allow_commands=True)
            self.assertEqual(first["status"], "success")
            self.assertEqual(mock.call_count, 2)
            self.assertEqual([r["status"] for r in run(p, allow_commands=True)["nodes"]], ["HIT", "HIT"])
            (self.root / "other.txt").write_text("Edited narration")
            self.assertEqual([r["status"] for r in run(p, allow_commands=True)["nodes"]], ["HIT", "BUILT"])
            self.assertEqual(mock.call_count, 3)
            (self.root / "voice.onnx.json").write_text('{"phoneme_type":"espeak","revision":2}')
            self.assertEqual([r["status"] for r in plan(p)], ["BUILD", "BUILD"])

    def test_bad_voice_or_text_rejected_before_execution(self):
        p = self.project()
        with patch("shotcache.actions.local_process") as mock:
            (self.root / "text.txt").write_text("   ")
            self.assertEqual(run(p, allow_commands=True)["status"], "failed")
            (self.root / "text.txt").write_bytes(b"\xff")
            self.assertEqual(run(p, allow_commands=True)["status"], "failed")
            (self.root / "text.txt").write_text("hello")
            (self.root / "voice.onnx.json").write_text('{"phoneme_type":"g2pw"}')
            result = run(p, allow_commands=True)
            self.assertEqual(result["status"], "failed")
            self.assertIn("eSpeak", result["error"])
            mock.assert_not_called()

    def test_invalid_or_truncated_audio_is_never_cached(self):
        p = self.project()
        def invalid(argv, *, cwd, timeout):
            Path(argv[argv.index("--output-file") + 1]).write_bytes(b"bad")
        with patch("shotcache.actions.local_process", side_effect=invalid):
            self.assertEqual(run(p, allow_commands=True)["status"], "failed")
        def truncated(argv, *, cwd, timeout):
            self.synthesize(argv, cwd=cwd, timeout=timeout)
            path = Path(argv[argv.index("--output-file") + 1])
            path.write_bytes(path.read_bytes()[:-2])
        with patch("shotcache.actions.local_process", side_effect=truncated):
            result = run(p, allow_commands=True)
            self.assertEqual(result["status"], "failed")
            self.assertIn("truncated", result["error"])
        self.assertEqual(plan(p)[0]["status"], "BUILD")

    def test_manifest_rejects_bad_fields(self):
        import copy
        original = copy.deepcopy(self.spec)
        for key, value in (("speaker", -1), ("length_scale", True), ("model", "words"),
                           ("runtime", ""), ("config", "unknown"), ("timeout", 0)):
            with self.subTest(key=key):
                self.spec = copy.deepcopy(original)
                self.spec["nodes"]["a"]["action"][key] = value
                with self.assertRaises(ShotCacheError):
                    self.project()
