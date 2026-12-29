"""Bounded scheduling, cache identity, failure behaviour and CLI coverage."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from shotcache.engine import run
from shotcache.model import ShotCacheError, load_project
from shotcache.storage import Cache


def color(value):
    return {"outputs": {"video": "clip.mp4"}, "action": {
        "type": "ffmpeg.color", "color": value, "width": 64, "height": 64,
        "fps": 12, "seconds": 1}}


class ParallelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.manifest = self.root / "shotcache.json"

    def project(self, nodes):
        self.manifest.write_text(json.dumps({"version": 1, "nodes": nodes}), encoding="utf-8")
        return load_project(self.manifest)

    @staticmethod
    def fake_output(node, **kwargs):
        for output in kwargs["outputs"].values():
            output.write_bytes(json.dumps(node.action, sort_keys=True).encode())

    def test_independent_nodes_overlap_dependencies_wait_and_limit_is_respected(self):
        nodes = {n: color(c) for n, c in (("a", "#000000"), ("b", "#111111"), ("c", "#222222"))}
        nodes["film"] = {"needs": ["a", "b", "c"], "outputs": {"video": "film.mp4"},
                         "action": {"type": "ffmpeg.concat", "clips": ["a:video", "b:video", "c:video"]}}
        project = self.project(nodes)
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = peak = 0
        complete = set()

        def action(node, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                if node.id == "film":
                    self.assertEqual(complete, {"a", "b", "c"})
                    self.assertEqual(len(kwargs["deps"]), 3)
            try:
                if node.id in {"a", "b"}:
                    barrier.wait(timeout=10)
                self.fake_output(node, **kwargs)
            finally:
                with lock:
                    active -= 1
                    complete.add(node.id)

        with patch("shotcache.engine.tool_identity", return_value="test"), patch("shotcache.engine.execute", action):
            cold = run(project, jobs=2)
            self.assertEqual(cold["status"], "success")
            self.assertEqual([r["node"] for r in cold["nodes"]], list(project.order))
            self.assertEqual([r["status"] for r in cold["nodes"]], ["BUILT"] * 4)
            self.assertEqual(peak, 2)
            warm = run(project, jobs=4)
            self.assertEqual([r["status"] for r in warm["nodes"]], ["HIT"] * 4)
            self.assertEqual([r["key"] for r in warm["nodes"]], [r["key"] for r in cold["nodes"]])
            self.assertEqual(Cache(self.root).load_report(), warm)

    def test_identical_keys_execute_only_once(self):
        project = self.project({"a": color("#111111"), "b": color("#111111")})
        with patch("shotcache.engine.tool_identity", return_value="test"), patch(
                "shotcache.engine.execute", side_effect=self.fake_output) as execute:
            report = run(project, jobs=2)
        self.assertEqual(report["status"], "success")
        self.assertEqual(execute.call_count, 1)
        self.assertEqual([r["status"] for r in report["nodes"]], ["BUILT", "HIT"])
        self.assertEqual(report["nodes"][0]["key"], report["nodes"][1]["key"])
        self.assertEqual(list(Cache(self.root).quarantine.iterdir()), [])

    def test_expensive_actions_share_one_slot_but_cpu_work_can_overlap(self):
        nodes = {"cpu": color("#111111")}
        for i in range(3):
            nodes[f"job{i}"] = {"outputs": {"file": "out.txt"}, "action": {
                "type": "command", "argv": [sys.executable, "-c", str(i), "{output:file}"]}}
        project = self.project(nodes)
        lock = threading.Lock()
        both = threading.Barrier(2)
        expensive = 0
        calls = []

        def action(node, **kwargs):
            nonlocal expensive
            with lock:
                calls.append(node.id)
                if node.id.startswith("job"):
                    expensive += 1
                    self.assertEqual(expensive, 1)
            try:
                if node.id in {"cpu", "job0"}:
                    both.wait(timeout=10)
                self.fake_output(node, **kwargs)
            finally:
                if node.id.startswith("job"):
                    with lock:
                        expensive -= 1

        with patch("shotcache.engine.tool_identity", return_value="test"), patch("shotcache.engine.execute", action):
            report = run(project, jobs=4, allow_commands=True)
        self.assertEqual(report["status"], "success")
        self.assertCountEqual(calls, nodes)

    def test_failure_stops_dispatch_but_drains_running_work(self):
        nodes = {n: color(c) for n, c in (("a", "#000000"), ("b", "#111111"), ("c", "#222222"))}
        project = self.project(nodes)
        barrier = threading.Barrier(2)
        calls = []
        release = threading.Event()
        from concurrent.futures import wait as actual_wait

        def first_completed(*args, **kwargs):
            result = actual_wait(*args, **kwargs)
            release.set()
            return result

        def action(node, **kwargs):
            calls.append(node.id)
            barrier.wait(timeout=10)
            if node.id == "a":
                raise ShotCacheError("deliberate failure")
            self.assertTrue(release.wait(timeout=10))
            self.fake_output(node, **kwargs)

        with patch("shotcache.engine.tool_identity", return_value="test"), patch(
                "shotcache.engine.execute", action), patch("shotcache.engine.wait", first_completed):
            report = run(project, jobs=2)
            self.assertEqual(report["status"], "failed")
            self.assertEqual([r["status"] for r in report["nodes"]], ["FAILED", "BUILT"])
            self.assertCountEqual(calls, ["a", "b"])
            self.assertEqual(list(Cache(self.root).staging.iterdir()), [])
            with Cache(self.root).lock():
                pass
        with patch("shotcache.engine.tool_identity", return_value="test"), patch(
                "shotcache.engine.execute", side_effect=self.fake_output):
            self.assertEqual([r["status"] for r in run(project, jobs=2)["nodes"]], ["BUILT", "HIT", "BUILT"])

    def test_interrupt_drains_work_before_releasing_project_lock(self):
        project = self.project({"a": color("#000000"), "b": color("#111111")})
        from concurrent.futures import wait as actual_wait
        interrupted = False

        def interrupt_once(*args, **kwargs):
            nonlocal interrupted
            if not interrupted:
                interrupted = True
                raise KeyboardInterrupt
            return actual_wait(*args, **kwargs)

        with patch("shotcache.engine.tool_identity", return_value="test"), patch(
                "shotcache.engine.execute", side_effect=self.fake_output), patch("shotcache.engine.wait", interrupt_once):
            report = run(project, jobs=2)
        self.assertEqual(report["status"], "interrupted")
        self.assertEqual([r["status"] for r in report["nodes"]], ["BUILT", "BUILT"])
        with Cache(self.root).lock():
            self.assertEqual(list(Cache(self.root).staging.iterdir()), [])

    def test_unexpected_worker_error_is_reported_and_stops_dependents(self):
        project = self.project({"a": color("#111111"), "b": {
            "needs": ["a"], "outputs": {"video": "clip.mp4"}, "action": {
                "type": "ffmpeg.concat", "clips": ["a:video"]}}})
        with patch("shotcache.engine.tool_identity", return_value="test"), patch(
                "shotcache.engine.execute", side_effect=RuntimeError("sensitive detail")) as execute:
            report = run(project, jobs=2)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(execute.call_count, 1)
        self.assertEqual([r["status"] for r in report["nodes"]], ["FAILED"])
        self.assertNotIn("sensitive detail", json.dumps(report))
        self.assertEqual(Cache(self.root).load_report(), report)

    def test_invalid_limits_do_not_create_cache(self):
        project = self.project({"a": color("#000000")})
        for jobs in (0, -1, 33, True, 1.5):
            with self.subTest(jobs=jobs), self.assertRaisesRegex(ShotCacheError, "jobs must"):
                run(project, jobs=jobs)
        self.assertFalse(Cache(self.root).root.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "media tools required")
    def test_real_parallel_media_cli_and_warm_serial_compatibility(self):
        self.project({"a": color("#333333"), "b": color("#444444")})
        command = [sys.executable, "-m", "shotcache", "run", "-f", str(self.manifest), "--json"]
        cold = json.loads(subprocess.check_output(command + ["--jobs", "2"], text=True))
        self.assertEqual([r["status"] for r in cold["nodes"]], ["BUILT", "BUILT"])
        warm = json.loads(subprocess.check_output(command, text=True))
        self.assertEqual([r["status"] for r in warm["nodes"]], ["HIT", "HIT"])
        self.assertEqual([r["key"] for r in cold["nodes"]], [r["key"] for r in warm["nodes"]])
