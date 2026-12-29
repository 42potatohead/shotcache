"""Blender frame adapter: validated recipe, safe staging, and cache behavior."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shotcache.engine import plan, run
from shotcache.model import ShotCacheError, load_project


class BlenderFrameTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "scene.blend").write_bytes(b"fixture-scene")
        self.spec = {"version": 1, "nodes": {"frame": {
            "inputs": {"scene": "scene.blend"}, "outputs": {"frame": "frame.png"},
            "action": {"type": "blender.frame", "scene": "scene", "frame": 12,
                       "runtime": "blender-fixture", "threads": 2, "timeout": 30},
        }}}
        mock = patch("shotcache.actions.executable", return_value=Path(sys.executable))
        mock.start()
        self.addCleanup(mock.stop)

    def project(self):
        manifest = self.root / "shotcache.json"
        manifest.write_text(json.dumps(self.spec))
        return load_project(manifest)

    def render(self, argv, *, cwd, timeout):
        self.assertIn("--disable-autoexec", argv)
        self.assertLess(argv.index("--disable-autoexec"), argv.index("--render-frame"))
        self.assertEqual(argv[argv.index("--render-format") + 1], "PNG")
        self.assertEqual(argv[argv.index("--threads") + 1], "2")
        self.assertEqual(timeout, 30)
        path = Path(argv[argv.index("--disable-autoexec") + 1])
        self.assertEqual(path.read_bytes(), b"fixture-scene")
        self.assertNotEqual(path, self.root / "scene.blend")
        frame = int(argv[argv.index("--render-frame") + 1])
        (cwd / f"frame_{frame:04d}.png").write_bytes(b"\x89PNG\r\n\x1a\n" + str(frame).encode())

    def test_frame_opt_in_and_cache(self):
        with patch("shotcache.actions.local_process", side_effect=self.render) as mock:
            project = self.project()
            self.assertEqual(plan(project)[0]["status"], "BUILD")
            mock.assert_not_called()
            with self.assertRaisesRegex(ShotCacheError, "allow-commands"):
                run(project)
            mock.assert_not_called()
            result = run(project, allow_commands=True)
            self.assertEqual(result["status"], "success")
            self.assertEqual(mock.call_count, 1)
            self.assertEqual((self.root / result["nodes"][0]["outputs"]["frame"]).read_bytes(),
                             b"\x89PNG\r\n\x1a\n12")
            self.assertEqual(run(project, allow_commands=True)["nodes"][0]["status"], "HIT")
            self.assertEqual(mock.call_count, 1)
            self.spec["nodes"]["frame"]["action"]["frame"] = 13
            self.assertEqual(run(self.project(), allow_commands=True)["nodes"][0]["status"], "BUILT")
            self.assertEqual(mock.call_count, 2)
            self.spec["nodes"]["frame"]["action"]["runtime"] = "new-blender-environment"
            self.assertEqual(run(self.project(), allow_commands=True)["nodes"][0]["status"], "BUILT")
            self.assertEqual(mock.call_count, 3)

    def test_missing_or_invalid_png_never_cached(self):
        project = self.project()
        with patch("shotcache.actions.local_process"):
            self.assertEqual(run(project, allow_commands=True)["status"], "failed")
        def bad_render(_argv, *, cwd, timeout):
            (cwd / "frame_0012.png").write_bytes(b"not PNG")
        with patch("shotcache.actions.local_process", side_effect=bad_render):
            result = run(project, allow_commands=True)
            self.assertEqual(result["status"], "failed")
            self.assertIn("PNG", result["error"])
        self.assertEqual(plan(project)[0]["status"], "BUILD")

    def test_invalid_blender_spec(self):
        import copy
        original = copy.deepcopy(self.spec)
        for key, value in (("frame", 0), ("frame", True), ("scene", "unknown"), ("threads", 0),
                           ("runtime", ""), ("timeout", 0)):
            with self.subTest(key=key):
                self.spec = copy.deepcopy(original)
                self.spec["nodes"]["frame"]["action"][key] = value
                with self.assertRaises(ShotCacheError):
                    self.project()
        self.spec = copy.deepcopy(original)
        self.spec["nodes"]["frame"]["outputs"]["frame"] = "result.mp4"
        with self.assertRaises(ShotCacheError):
            self.project()
