"""Exercise the installed CLI demo, without invoking arbitrary command actions."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shotcache.demo import run_demo
from shotcache.model import ShotCacheError


class DemoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def cli(self, *args: str, **kwargs):
        return subprocess.run([sys.executable, "-m", "shotcache", "demo", *args],
                              capture_output=True, text=True, encoding="utf-8", **kwargs)

    def test_missing_destination_argument(self):
        proc = self.cli()
        self.assertEqual(proc.returncode, 2)
        self.assertIn("NEW_DIRECTORY", proc.stderr)

    def test_existing_file_or_directory_is_never_overwritten(self):
        directory = self.root / "existing"
        directory.mkdir()
        sentinel = directory / "keep.txt"
        sentinel.write_bytes(b"do not modify")
        file = self.root / "file"
        file.write_bytes(b"file data")
        for path in (directory, file):
            with self.subTest(path=path):
                proc = self.cli(str(path))
                self.assertEqual(proc.returncode, 2)
                self.assertIn("already exists", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(sentinel.read_bytes(), b"do not modify")
        self.assertEqual(file.read_bytes(), b"file data")
        self.assertEqual(list(directory.iterdir()), [sentinel])

    @unittest.skipIf(os.name == "nt", "Windows symlink permissions vary")
    def test_existing_and_dangling_links_are_not_followed(self):
        external = self.root / "existing"
        external.mkdir()
        keep = external / "keep"
        keep.write_bytes(b"unchanged")
        nonexistent = self.root / "not-created"
        for target in (external, nonexistent):
            with self.subTest(target=target):
                destination = self.root / f"link-{target.name}"
                destination.symlink_to(target, target_is_directory=True)
                proc = self.cli(str(destination))
                self.assertEqual(proc.returncode, 2)
                self.assertIn("already exists", proc.stderr)
                self.assertTrue(destination.is_symlink())
        self.assertEqual(keep.read_bytes(), b"unchanged")
        self.assertFalse(nonexistent.exists())

    def test_parent_must_already_exist_and_be_directory(self):
        missing = self.root / "missing"
        file = self.root / "file"
        file.write_text("keep", encoding="utf-8")
        for parent in (missing, file):
            with self.subTest(parent=parent):
                proc = self.cli(str(parent / "demo"))
                self.assertEqual(proc.returncode, 2)
                self.assertIn("parent must exist and be a directory", proc.stderr)
        self.assertFalse(missing.exists())
        self.assertEqual(file.read_text(encoding="utf-8"), "keep")

    def test_missing_media_tools_leave_no_project(self):
        destination = self.root / "missing-tools"
        env = {**os.environ, "PATH": ""}
        proc = self.cli(str(destination), env=env)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("Install FFmpeg", proc.stderr)
        self.assertIn("ffmpeg", proc.stderr)
        self.assertIn("ffprobe", proc.stderr)
        self.assertFalse(destination.exists())
        # Check the individually missing probe as well.
        with patch("shotcache.demo.shutil.which", side_effect=lambda tool:
                   sys.executable if tool == "ffmpeg" else None):
            with self.assertRaisesRegex(ShotCacheError, "missing: ffprobe"):
                run_demo(destination)
        self.assertFalse(destination.exists())

    def test_destination_creation_race_never_overwrites(self):
        destination = self.root / "racing"

        def which(tool):
            if tool == "ffmpeg":
                destination.mkdir()
                (destination / "someone-elses-file").write_text("keep", encoding="utf-8")
            return sys.executable

        with patch("shotcache.demo.shutil.which", side_effect=which):
            with self.assertRaisesRegex(ShotCacheError, "already exists"):
                run_demo(destination)
        self.assertEqual(list(destination.iterdir()), [destination / "someone-elses-file"])
        self.assertEqual((destination / "someone-elses-file").read_text(encoding="utf-8"), "keep")

    def test_failed_and_interrupted_builds_keep_diagnostics(self):
        for status, error in (("failed", ShotCacheError), ("interrupted", KeyboardInterrupt)):
            with self.subTest(status=status):
                destination = self.root / status
                report = {"schema": 1, "status": status, "elapsed_seconds": 0,
                          "nodes": [{"node": "shot01", "status": "FAILED"}],
                          "error": "synthetic test failure"}
                with patch("shotcache.demo.shutil.which", return_value=sys.executable), \
                     patch("shotcache.demo.run", return_value=report) as execute:
                    with self.assertRaises(error):
                        run_demo(destination)
                # No opt-in flags are ever passed into the normal run().
                self.assertEqual(execute.call_args.kwargs, {})
                self.assertTrue((destination / "initial.json").is_file())
                self.assertEqual(json.loads((destination / "01-cold.json").read_text()), report)
                self.assertFalse((destination / "film.mp4").exists())
                self.assertFalse((destination / "demo-summary.json").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and ffprobe required")
    def test_real_packaged_cli_demo_cold_warm_edit_and_export(self):
        destination = self.root / "demo with spaces"
        proc = self.cli(str(destination), "--json", timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary, json.loads((destination / "demo-summary.json").read_text()))
        self.assertEqual(summary["status"], "success")
        self.assertEqual([(r["phase"], r["built"], r["hit"], r["failed"]) for r in summary["rounds"]],
                         [("cold", 11, 0, 0), ("warm", 0, 11, 0), ("edited", 2, 9, 0)])
        manifest = json.loads((destination / "shotcache.json").read_text())
        initial = json.loads((destination / "initial.json").read_text())
        self.assertEqual(set(row["action"]["type"] for row in manifest["nodes"].values()),
                         {"ffmpeg.color", "ffmpeg.concat"})
        self.assertEqual([key for key in manifest["nodes"] if manifest["nodes"][key] != initial["nodes"][key]],
                         ["shot04"])
        for row in summary["rounds"]:
            report = json.loads((destination / row["report"]).read_text())
            self.assertEqual(report["status"], "success")
            self.assertEqual(len(report["nodes"]), 11)
        edited = json.loads((destination / "03-edited.json").read_text())
        self.assertEqual({r["node"] for r in edited["nodes"] if r["status"] == "BUILT"}, {"shot04", "assemble"})
        last = json.loads((destination / ".shotcache/last-run.json").read_text())
        self.assertEqual(last, edited)
        html = (destination / "report.html").read_text(encoding="utf-8")
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertNotIn("<script>", html)
        self.assertIn("Cache hits", html)
        film = destination / "film.mp4"
        assembled = next(r for r in edited["nodes"] if r["node"] == "assemble")
        cached = destination / assembled["outputs"]["video"]
        expected = hashlib.sha256(cached.read_bytes()).hexdigest()
        self.assertEqual(hashlib.sha256(film.read_bytes()).hexdigest(), expected)
        ffprobe = shutil.which("ffprobe")
        assert ffprobe is not None
        probe = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                                "stream=width,height,codec_type,nb_frames,duration", "-of", "json", str(film)],
                               capture_output=True, text=True, check=True, timeout=30)
        streams = json.loads(probe.stdout)["streams"]
        self.assertEqual(len(streams), 1)
        stream = streams[0]
        self.assertEqual((stream["codec_type"], stream["width"], stream["height"]), ("video", 320, 180))
        self.assertAlmostEqual(float(stream["duration"]), 5.0, places=2)
        self.assertEqual(int(stream["nb_frames"]), 60)
        # The exported video is an independent copy, not a link into the cache.
        film.write_bytes(b"edited external copy")
        self.assertEqual(hashlib.sha256(cached.read_bytes()).hexdigest(), expected)
        # Running the demo a second time is refused without altering the project.
        retry = self.cli(str(destination))
        self.assertEqual(retry.returncode, 2)
        self.assertEqual(film.read_bytes(), b"edited external copy")
        self.assertEqual(json.loads((destination / "demo-summary.json").read_text()), summary)
