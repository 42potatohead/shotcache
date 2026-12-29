from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from shotcache.engine import export_artifact, plan, run
from shotcache.model import ShotCacheError, load_project
from shotcache.storage import Cache


class ProjectTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.file = self.root / "shotcache.json"
        self.script = self.root / "copy.py"
        self.script.write_text("import pathlib,sys\na,b=map(pathlib.Path,sys.argv[1:]); b.write_bytes(a.read_bytes())\n")
        (self.root / "source.txt").write_text("first")
        self.spec = {"version": 1, "nodes": {
            "a": {"inputs": {"script": "copy.py", "source": "source.txt"},
                  "outputs": {"result": "a.txt"}, "action": {"type": "command", "argv":
                  [sys.executable, "{input:script}", "{input:source}", "{output:result}"]}},
            "b": {"needs": ["a"], "inputs": {"script": "copy.py"}, "outputs": {"result": "b.txt"},
                  "action": {"type": "command", "argv":
                  [sys.executable, "{input:script}", "{dep:a:result}", "{output:result}"]}},
        }}

    def project(self):
        self.file.write_text(json.dumps(self.spec))
        return load_project(self.file)

    def execute(self, *targets, **kwargs):
        return run(self.project(), list(targets), allow_commands=True, **kwargs)

    @staticmethod
    def statuses(report):
        return [row["status"] for row in report["nodes"]]

    def test_cold_warm_changed_inputs(self):
        project = self.project()
        self.assertEqual([r["status"] for r in plan(project)], ["BUILD", "WAIT"])
        self.assertFalse((self.root / ".shotcache").exists())
        cold = self.execute()
        self.assertEqual(self.statuses(cold), ["BUILT", "BUILT"])
        self.assertEqual((self.root / cold["nodes"][1]["outputs"]["result"]).read_text(), "first")
        self.assertEqual(self.statuses(self.execute()), ["HIT", "HIT"])
        (self.root / "source.txt").write_text("second")
        self.assertIn("inputs changed", plan(self.project())[0]["reason"])
        self.assertEqual(self.statuses(self.execute()), ["BUILT", "BUILT"])
        (self.root / "source.txt").write_text("first")
        self.assertEqual(self.statuses(self.execute()), ["HIT", "HIT"])

    def test_export_cli_copies_verified_artifact_without_running(self):
        report = self.execute()
        before = (self.root / ".shotcache/last-run.json").read_bytes()
        target = self.root / "export with spaces.txt"
        result = subprocess.run(
            [sys.executable, "-m", "shotcache", "export", "-f", str(self.file),
             "b:result", str(target)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(), "first")
        self.assertEqual((self.root / ".shotcache/last-run.json").read_bytes(), before)
        target.write_text("edited")
        self.assertEqual((self.root / report["nodes"][1]["outputs"]["result"]).read_text(), "first")
        self.assertEqual(self.statuses(self.execute()), ["HIT", "HIT"])

    def test_export_rejects_cold_stale_and_corrupt_artifacts(self):
        target = self.root / "export.txt"
        with self.assertRaisesRegex(ShotCacheError, "No cache"):
            export_artifact(self.project(), "b:result", target)
        report = self.execute()
        (self.root / "source.txt").write_text("changed")
        with self.assertRaisesRegex(ShotCacheError, "no current verified"):
            export_artifact(self.project(), "b:result", target)
        (self.root / "source.txt").write_text("first")
        (self.root / report["nodes"][1]["outputs"]["result"]).write_text("corrupt")
        with self.assertRaisesRegex(ShotCacheError, "no current verified"):
            export_artifact(self.project(), "b:result", target)
        self.assertFalse(target.exists())

    def test_export_never_uses_stale_last_run_report(self):
        self.execute()
        self.execute("a")
        target = self.root / "export.txt"
        export_artifact(self.project(), "b:result", target)
        self.assertEqual(target.read_text(), "first")

    def test_export_refuses_overwrite_or_cache_destination(self):
        self.execute()
        target = self.root / "existing.txt"
        target.write_text("keep")
        with self.assertRaisesRegex(ShotCacheError, "already exists"):
            export_artifact(self.project(), "b:result", target)
        self.assertEqual(target.read_text(), "keep")
        with self.assertRaisesRegex(ShotCacheError, "outside the cache"):
            export_artifact(self.project(), "b:result", self.root / ".shotcache/export.txt")
        with self.assertRaisesRegex(ShotCacheError, "directory must exist"):
            export_artifact(self.project(), "b:result", self.root / "missing/export.txt")
        for reference in ("a", "missing:result", "b:missing", "b:result:extra"):
            with self.subTest(reference=reference), self.assertRaises(ShotCacheError):
                export_artifact(self.project(), reference, self.root / "new.txt")

    @unittest.skipIf(os.name == "nt", "Windows symlinks may require developer mode")
    def test_export_rejects_symlink_destinations(self):
        self.execute()
        target = self.root / "link.txt"
        target.symlink_to(self.root / "missing.txt")
        with self.assertRaisesRegex(ShotCacheError, "already exists"):
            export_artifact(self.project(), "b:result", target)
        self.assertFalse((self.root / "missing.txt").exists())
        alias = self.root / "cache-alias"
        alias.symlink_to(self.root / ".shotcache", target_is_directory=True)
        with self.assertRaisesRegex(ShotCacheError, "outside the cache"):
            export_artifact(self.project(), "b:result", alias / "file.txt")

    def test_export_does_not_publish_bad_copy(self):
        self.execute()
        target = self.root / "export.txt"
        with patch("shotcache.engine.shutil.copyfileobj", side_effect=lambda src, dst: dst.write(b"bad")):
            with self.assertRaisesRegex(ShotCacheError, "changed during export"):
                export_artifact(self.project(), "b:result", target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".shotcache-export-*")), [])

    def test_export_destination_race_does_not_overwrite(self):
        self.execute()
        target = self.root / "export.txt"
        link = os.link

        def competing_write(src, dst):
            Path(dst).write_text("someone else")
            return link(src, dst)

        with patch("shotcache.engine.os.link", side_effect=competing_write):
            with self.assertRaisesRegex(ShotCacheError, "already exists"):
                export_artifact(self.project(), "b:result", target)
        self.assertEqual(target.read_text(), "someone else")
        self.assertEqual(list(self.root.glob(".shotcache-export-*")), [])

    def test_export_respects_project_lock(self):
        self.execute()
        with Cache(self.root).lock():
            with self.assertRaisesRegex(ShotCacheError, "Another build"):
                export_artifact(self.project(), "b:result", self.root / "export.txt")
        self.assertFalse((self.root / "export.txt").exists())

    def test_invalid_manifest_json_and_action_type_have_clean_errors(self):
        for text in ('{"version":1,"nodes":{"a":{"action":{"type":[]},"outputs":{"r":"r"}}}}',
                     '{"version":1,"nodes":{},"overflow":1e400}',
                     r'{"version":1,"nodes":{},"bad":"☃\ud800"}'):
            with self.subTest(text=text):
                self.file.write_text(text, encoding="utf-8")
                result = subprocess.run([sys.executable, "-m", "shotcache", "plan", "-f", str(self.file)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_malformed_report_recovers_cleanly(self):
        self.execute()
        report_file = self.root / ".shotcache/last-run.json"
        report_file.write_text(json.dumps({"schema": 1, "status": "success", "elapsed_seconds": 0,
                                           "nodes": [{"node": [], "status": "HIT"}]}))
        result = subprocess.run([sys.executable, "-m", "shotcache", "report", "-f", str(self.file)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.statuses(self.execute()), ["HIT", "HIT"])

    def test_maintenance_cli(self):
        self.execute()
        for verb in ("cache-info", "prune-quarantine"):
            result = subprocess.run([sys.executable, "-m", "shotcache", verb, "-f", str(self.file), "--json"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            if verb == "cache-info":
                self.assertEqual(data["objects"]["entries"], 2)
            else:
                self.assertFalse(data["applied"])

    def test_html_report_is_portable_and_escapes_metadata(self):
        self.execute()
        # Deliberately inject report contents that could otherwise become markup.
        file = self.root / ".shotcache/last-run.json"
        report = json.loads(file.read_text())
        report["nodes"][0]["reason"] = "<script>alert(1)</script> & Unicode 漢字"
        report["nodes"][0]["outputs"]["result"] = '"><img src=x onerror=alert(1)>'
        file.write_text(json.dumps(report, ensure_ascii=True))
        command = [sys.executable, "-m", "shotcache", "report", "-f", str(self.file), "--html"]
        result = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("<!doctype html>"))
        self.assertIn("Content-Security-Policy", result.stdout)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; Unicode 漢字", result.stdout)
        self.assertIn("&quot;&gt;&lt;img src=x onerror=alert(1)&gt;", result.stdout)
        self.assertNotIn("<script>", result.stdout)
        self.assertNotIn("<img src=", result.stdout)
        self.assertNotIn("http://", result.stdout)
        self.assertNotIn("https://", result.stdout)
        self.assertEqual(json.loads(file.read_text()), report)

    def test_content_not_mtime(self):
        first = self.execute()
        os.utime(self.root / "source.txt", None)
        self.assertEqual(self.statuses(self.execute()), ["HIT", "HIT"])
        self.assertEqual(first["nodes"][0]["key"], self.execute()["nodes"][0]["key"])

    def test_changed_recipe_same_output_does_not_rebuild_downstream(self):
        self.execute()
        self.spec["nodes"]["a"]["action"]["timeout"] = 20
        self.assertEqual(self.statuses(self.execute()), ["BUILT", "HIT"])

    def test_order_independent_needs_and_node_map(self):
        self.spec["nodes"]["c"] = json.loads(json.dumps(self.spec["nodes"]["a"]))
        self.spec["nodes"]["b"]["needs"].append("c")
        self.execute()
        self.spec["nodes"]["b"]["needs"].reverse()
        self.spec["nodes"] = dict(reversed(list(self.spec["nodes"].items())))
        rows = self.execute()["nodes"]
        self.assertTrue(all(row["status"] == "HIT" for row in rows), rows)

    def test_corrupt_output_rebuilds_and_downstream_hits(self):
        report = self.execute()
        file = self.root / report["nodes"][0]["outputs"]["result"]
        file.write_text("modified!")
        self.assertEqual(self.statuses(self.execute()), ["BUILT", "HIT"])
        self.assertEqual(file.read_text(), "first")
        self.assertEqual(len(list((self.root / ".shotcache" / "quarantine").iterdir())), 1)
        file.unlink()
        self.assertEqual(self.statuses(self.execute()), ["BUILT", "HIT"])

    def test_failed_stage_not_committed_and_resume(self):
        self.script.write_text(
            "import pathlib,sys\na,b=map(pathlib.Path,sys.argv[1:]); b.write_bytes(a.read_bytes()); "
            "sys.exit(7 if a.read_text() == 'fail' else 0)\n")
        self.execute("a")
        self.spec["nodes"]["b"]["inputs"]["gate"] = "gate.txt"
        self.spec["nodes"]["b"]["action"]["argv"][2] = "{input:gate}"
        (self.root / "gate.txt").write_text("fail")
        fail = self.execute()
        self.assertEqual(self.statuses(fail), ["HIT", "FAILED"])
        self.assertEqual(fail["status"], "failed")
        self.assertFalse((self.root / ".shotcache" / "objects" / fail["nodes"][1]["key"]).exists())
        (self.root / "gate.txt").write_text("good")
        self.assertEqual(self.statuses(self.execute()), ["HIT", "BUILT"])

    def test_command_must_be_explicitly_enabled_and_plan_read_only(self):
        project = self.project()
        plan(project)
        with self.assertRaisesRegex(ShotCacheError, "allow-commands"):
            run(project)
        self.assertFalse((self.root / ".shotcache").exists())

    def test_command_data_no_shell_interpolation(self):
        self.script.write_text("import pathlib,sys; pathlib.Path(sys.argv[2]).write_text(sys.argv[1])")
        dangerous = "$(touch should-not-exist); & | \"quoted\""
        self.spec["nodes"]["a"]["action"]["argv"] = [sys.executable, "{input:script}", dangerous, "{output:result}"]
        report = self.execute("a")
        self.assertEqual((self.root / report["nodes"][0]["outputs"]["result"]).read_text(), dangerous)
        self.assertFalse((self.root / "should-not-exist").exists())

    def test_targets_only_build_prerequisites(self):
        self.assertEqual([r["node"] for r in self.execute("a")["nodes"]], ["a"])
        self.assertEqual(self.statuses(self.execute("b")), ["HIT", "BUILT"])

    def test_missing_output_or_extra_file_rejected(self):
        self.script.write_text("pass")
        fail = self.execute("a")
        self.assertEqual(fail["status"], "failed")
        self.assertFalse((self.root / ".shotcache" / "objects" / fail["nodes"][0]["key"]).exists())
        self.script.write_text("import pathlib,sys; p=pathlib.Path(sys.argv[2]); p.write_text('ok'); p.with_name('extra').write_text('x')")
        fail = self.execute("a")
        self.assertEqual(fail["status"], "failed")

    def test_dependency_snapshot_protects_committed_file(self):
        self.execute("a")
        evil = self.root / "alter.py"
        evil.write_text("import pathlib,sys; a,b=map(pathlib.Path,sys.argv[1:]); a.write_text('altered'); b.write_text('ok')")
        self.spec["nodes"]["b"]["inputs"]["script"] = "alter.py"
        self.assertEqual(self.statuses(self.execute()), ["HIT", "BUILT"])
        self.assertEqual(self.statuses(self.execute()), ["HIT", "HIT"])

    def test_validate_schema_references_and_cycles(self):
        self.spec["nodes"]["a"]["needs"] = ["b"]
        with self.assertRaisesRegex(ShotCacheError, "cycle"):
            self.project()
        del self.spec["nodes"]["a"]["needs"]
        self.spec["nodes"]["b"]["action"]["argv"][2] = "{dep:a:nope}"
        with self.assertRaisesRegex(ShotCacheError, "unknown output"):
            self.project()

    def test_traversal_and_cache_references(self):
        for path in ("../escape", "/tmp/escape", "C:/escape", "a\\b", ".shotcache/objects/test"):
            self.spec["nodes"]["a"]["inputs"]["source"] = path
            with self.subTest(path=path), self.assertRaises(ShotCacheError):
                self.project()
        self.spec["nodes"]["a"]["inputs"]["source"] = "source.txt"
        self.spec["nodes"]["a"]["outputs"]["result"] = "../escape"
        with self.assertRaises(ShotCacheError):
            self.project()

    @unittest.skipIf(os.name == "nt", "Windows symlinks may require developer mode")
    def test_symlink_inputs_and_cache_rejected(self):
        (self.root / "link").symlink_to(self.root / "source.txt")
        self.spec["nodes"]["a"]["inputs"]["source"] = "link"
        with self.assertRaisesRegex(ShotCacheError, "Symlink"):
            plan(self.project())
        self.spec["nodes"]["a"]["inputs"]["source"] = "source.txt"
        outside = self.root / "outside"
        outside.mkdir()
        (self.root / ".shotcache").symlink_to(outside)
        with self.assertRaisesRegex(ShotCacheError, "Symlink"):
            self.execute()
        self.assertEqual(list(outside.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "POSIX process-kill test")
    def test_process_kill_leaves_no_committed_partial_result_and_reuses_completed_nodes(self):
        self.execute("a")
        script = self.root / "slow.py"
        script.write_text("import pathlib,sys,time; p=pathlib.Path(sys.argv[1]); p.write_text('partial'); time.sleep(1.5); p.write_text('done')")
        self.spec["nodes"]["b"]["inputs"] = {"script": "slow.py"}
        self.spec["nodes"]["b"]["action"]["argv"] = [sys.executable, "{input:script}", "{output:result}"]
        self.project()
        proc = subprocess.Popen([sys.executable, "-m", "shotcache", "run", "-f", str(self.file),
                                 "--allow-commands", "--json"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 10
            while not list((self.root / ".shotcache" / "staging").glob("*/artifacts/b.txt")):
                if proc.poll() is not None or time.monotonic() > deadline:
                    self.fail("Slow child never produced a partial output.")
                time.sleep(.02)
            with self.assertRaisesRegex(ShotCacheError, "Another build"):
                with Cache(self.root).lock():
                    pass
            proc.kill()
            proc.wait(timeout=5)
            self.assertEqual(Cache(self.root).load_report()["status"], "running")
            self.assertEqual([r["status"] for r in plan(self.project())], ["HIT", "BUILD"])
            report = self.execute()
            self.assertEqual(self.statuses(report), ["HIT", "BUILT"])
            self.assertEqual((self.root / report["nodes"][1]["outputs"]["result"]).read_text(), "done")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    def test_duplicate_json_keys(self):
        self.file.write_text('{"version":1,"version":1,"nodes":{}}')
        with self.assertRaisesRegex(ShotCacheError, "Duplicate JSON key"):
            load_project(self.file)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and ffprobe")
class MediaTest(unittest.TestCase):
    def test_still_and_normalize_from_real_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=red:s=64x96", "-frames:v", "1", "-threads", "1",
                            str(root / "portrait.png")], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=blue:s=64x96:r=8:d=1", "-c:v", "libx264",
                            "-threads", "1", str(root / "original.mp4")], check=True)
            manifest = root / "shotcache.json"
            nodes = {
                "portrait": {"inputs": {"image": "portrait.png"}, "outputs": {"clip": "portrait.mp4"},
                             "action": {"type": "ffmpeg.still", "source": {"input": "image"},
                                        "width": 96, "height": 64, "fps": 12, "seconds": 1}},
                "original": {"inputs": {"video": "original.mp4"}, "outputs": {"clip": "format.mp4"},
                             "action": {"type": "ffmpeg.normalize", "source": {"input": "video"},
                                        "width": 96, "height": 64, "fps": 12}},
                "assembly": {"needs": ["portrait", "original"], "outputs": {"film": "film.mp4"},
                             "action": {"type": "ffmpeg.concat", "clips": ["portrait:clip", "original:clip"]}}}
            manifest.write_text(json.dumps({"version": 1, "nodes": nodes}))
            project = load_project(manifest)
            report = run(project)
            self.assertEqual(report["status"], "success", report)
            target = root / report["nodes"][-1]["outputs"]["film"]
            data = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(target)],
                                  capture_output=True, text=True, check=True)
            stream = json.loads(data.stdout)["streams"][0]
            self.assertEqual((stream["width"], stream["height"]), (96, 64))
            self.assertEqual(int(stream["nb_frames"]), 24)
            self.assertEqual(float(stream["duration"]), 2.0)
            self.assertEqual([n["status"] for n in run(project)["nodes"]], ["HIT"] * 3)
            # Changing only the still does not rebuild the other original clip.
            nodes["portrait"]["action"]["seconds"] = 2
            manifest.write_text(json.dumps({"version": 1, "nodes": nodes}))
            statuses = {n["node"]: n["status"] for n in run(load_project(manifest))["nodes"]}
            self.assertEqual(statuses, {"original": "HIT", "portrait": "BUILT", "assembly": "BUILT"})

    def test_normalize_anamorphic_clip_preserves_display_aspect(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=red:s=64x64:r=12:d=1", "-vf", "setsar=2",
                            "-c:v", "libx264", "-threads", "1", str(root / "wide.mp4")], check=True)
            manifest = root / "shotcache.json"
            manifest.write_text(json.dumps({"version": 1, "nodes": {
                "wide": {"inputs": {"video": "wide.mp4"}, "outputs": {"clip": "square.mp4"},
                         "action": {"type": "ffmpeg.normalize", "source": {"input": "video"},
                                    "width": 64, "height": 64, "fps": 12}}}}))
            report = run(load_project(manifest))
            self.assertEqual(report["status"], "success", report)
            target = root / report["nodes"][0]["outputs"]["clip"]
            pixels = subprocess.run(["ffmpeg", "-v", "error", "-i", str(target),
                                     "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                     "-threads", "1", "pipe:1"], capture_output=True, check=True).stdout
            def pixel(x, y):
                offset = (y * 64 + x) * 3
                return pixels[offset:offset + 3]
            # A 2:1 red source in a square canvas must have black top/bottom
            # bars; interpreting its storage dimensions as square would not.
            self.assertLess(max(pixel(32, 4)), 15)
            self.assertGreater(pixel(32, 32)[0], 220)
            self.assertLess(max(pixel(32, 59)), 15)

    def test_concat_rejects_incompatible_size_and_rate_before_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "shotcache.json"
            base = {"type": "ffmpeg.color", "color": "#123456",
                    "width": 64, "height": 64, "fps": 12, "seconds": 1}
            for changed in ({"width": 96}, {"fps": 8}):
                nodes = {
                    "a": {"outputs": {"clip": "a.mp4"}, "action": base},
                    "b": {"outputs": {"clip": "b.mp4"}, "action": dict(base, **changed)},
                    "join": {"needs": ["a", "b"], "outputs": {"result": "join.mp4"},
                             "action": {"type": "ffmpeg.concat", "clips": ["a:clip", "b:clip"]}}}
                manifest.write_text(json.dumps({"version": 1, "nodes": nodes}))
                report = run(load_project(manifest))
                self.assertEqual(report["status"], "failed", report)
                self.assertIn("incompatible clip geometry or frame rate", report["error"])
                self.assertFalse((root / ".shotcache/objects" / report["nodes"][-1]["key"]).exists())

    def test_still_from_dependency_and_format_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            script = root / "copy.py"
            script.write_text("import shutil,sys; shutil.copyfile(sys.argv[1],sys.argv[2])")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=green:s=64x64", "-frames:v", "1", "-threads", "1",
                            str(root / "image.png")], check=True)
            manifest = root / "shotcache.json"
            nodes = {
                "image": {"inputs": {"script": "copy.py", "image": "image.png"},
                          "outputs": {"frame": "image.png"},
                          "action": {"type": "command", "argv": [sys.executable,
                                     "{input:script}", "{input:image}", "{output:frame}"]}},
                "video": {"needs": ["image"], "outputs": {"clip": "video.mp4"},
                          "action": {"type": "ffmpeg.still", "source": {"dependency": "image:frame"},
                                     "width": 64, "height": 64, "fps": 12, "seconds": 1}}}
            manifest.write_text(json.dumps({"version": 1, "nodes": nodes}))
            report = run(load_project(manifest), allow_commands=True)
            self.assertEqual(report["status"], "success", report)
            nodes["image"]["outputs"]["frame"] = "image.txt"
            manifest.write_text(json.dumps({"version": 1, "nodes": nodes}))
            with self.assertRaisesRegex(ShotCacheError, "unsupported source format"):
                load_project(manifest)

    def test_real_ffmpeg_cli_ten_shots(self):
        script = Path(__file__).parents[1] / "examples" / "ten-shots" / "demo.py"
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "demo"
            proc = subprocess.run([sys.executable, str(script), str(destination)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json",
                                    str(destination / "film.mp4")], capture_output=True, text=True, check=True)
            streams = json.loads(probe.stdout)["streams"]
            self.assertEqual(len(streams), 1)
            self.assertEqual(streams[0]["codec_type"], "video")
            self.assertEqual(streams[0]["width"], 320)
            self.assertEqual(streams[0]["height"], 180)
            self.assertEqual(int(streams[0]["nb_frames"]), 60)
            self.assertEqual(float(streams[0]["duration"]), 5.0)


if __name__ == "__main__":
    unittest.main()
