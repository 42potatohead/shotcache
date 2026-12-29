"""Retention review must never mutate project data or claim uncertain work is obsolete."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

from shotcache.engine import run
from shotcache.model import ShotCacheError, load_project
from shotcache.retention import retention_plan
from shotcache.storage import Cache, unsafe_link


class RetentionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.manifest = self.root / "shotcache.json"
        self.source = self.root / "source.txt"
        self.source.write_text("first")
        (self.root / "other.txt").write_text("other")
        (self.root / "copy.py").write_text(
            "from pathlib import Path\nimport sys\nPath(sys.argv[2]).write_bytes(Path(sys.argv[1]).read_bytes())\n")
        self.spec: dict[str, Any] = {"version": 1, "nodes": {
            node: {"inputs": {"script": "copy.py", "source": source},
                   "outputs": {"result": f"{node}.txt"},
                   "action": {"type": "command", "argv":
                              [sys.executable, "{input:script}", "{input:source}", "{output:result}"]}}
            for node, source in (("a", "source.txt"), ("b", "other.txt"))
        }}

    def project(self):
        self.manifest.write_text(json.dumps(self.spec))
        return load_project(self.manifest)

    def build(self, *targets):
        report = run(self.project(), list(targets), allow_commands=True)
        self.assertEqual(report["status"], "success", report)
        return {row["node"]: row["key"] for row in report["nodes"]}

    @staticmethod
    def age(path):
        then = time.time() - 45 * 86400
        for file in [*path.rglob("*"), path]:
            # Windows Python versions do not all support utime without following
            # links. These fixtures are ordinary files/directories; never age a link.
            if os.utime in os.supports_follow_symlinks:
                os.utime(file, (then, then), follow_symlinks=False)
            else:
                assert not unsafe_link(file)
                os.utime(file, (then, then))

    def history(self):
        first = self.build()
        self.source.write_text("second")
        second = self.build("a")
        self.source.write_text("third")
        third = self.build("a")
        cache = Cache(self.root)
        for path in cache.objects.iterdir():
            self.age(path)
        return cache, first["a"], second["a"], third["a"], first["b"]

    @staticmethod
    def status(result, group):
        return {row["name"]: row["status"] for row in result[group]}

    def snapshot(self, cache):
        # Verify bytes and modification times (reading may update atime).
        return {str(path.relative_to(cache.root)): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in cache.root.rglob("*") if path.is_file() and not path.is_symlink()}

    def test_empty_cache_does_not_create_files(self):
        result = retention_plan(self.project())
        self.assertTrue(result["advisory_only"])
        self.assertEqual(result["review_bytes"], 0)
        self.assertFalse((self.root / ".shotcache").exists())
        for value in (0, -2, 1.5, True, 36501):
            with self.subTest(value=value), self.assertRaises(ShotCacheError):
                retention_plan(self.project(), older_than_days=cast(Any, value))

    def test_protect_current_and_previous_partial_run_and_review_old_stage(self):
        cache, first, second, third, other = self.history()
        # Reverting inputs restores the first key. Last run selected only a;
        # b is still current and third must remain protected by the report.
        self.source.write_text("first")
        stage = cache.start_stage()
        (stage / "partial").write_bytes(b"partial")
        self.age(stage)
        recent = cache.start_stage()
        unknown = cache.staging / "unowned"
        unknown.mkdir()
        self.age(unknown)
        project = self.project()
        before = self.snapshot(cache)
        with patch("shotcache.engine.execute", side_effect=AssertionError("must not execute")):
            result = retention_plan(project)
        self.assertEqual(result["blockers"], [])
        self.assertEqual(set(result["protected_keys"]), {first, third, other})
        self.assertEqual(self.status(result, "objects"),
                         {first: "keep", second: "review", third: "keep", other: "keep"})
        self.assertEqual(self.status(result, "staging"),
                         {stage.name: "review", recent.name: "keep", unknown.name: "skip"})
        rows = result["objects"] + result["staging"]
        self.assertEqual(result["review_bytes"], sum(x["bytes"] for x in rows if x["status"] == "review"))
        self.assertGreater(result["review_bytes"], 7)
        self.assertEqual(self.snapshot(cache), before)

    def test_recent_child_prevents_review_and_unverified_object_is_skipped(self):
        cache, first, second, _, _ = self.history()
        # Newest descendant mtime, not the top directory's mtime, controls age.
        artifact = cache.artifact(first, "a.txt")
        os.utime(artifact, None)
        cache.artifact(second, "a.txt").write_text("bad")
        self.age(cache.objects / second)
        statuses = self.status(retention_plan(self.project()), "objects")
        self.assertEqual(statuses[first], "keep")
        self.assertEqual(statuses[second], "skip")

    def test_any_pending_receipt_blocks_objects_and_stages(self):
        cache, first, second, _, _ = self.history()
        stage = cache.start_stage()
        self.age(stage)
        for node, prompt in (("a", "prompt"), ("removed_node", None)):
            with self.subTest(node=node, prompt=prompt):
                cache.mark_pending(first, node, "client", prompt)
                before = self.snapshot(cache)
                result = retention_plan(self.project())
                self.assertIn(first, result["protected_keys"])
                self.assertEqual(result["review_bytes"], 0)
                self.assertEqual(self.status(result, "objects")[second], "hold")
                self.assertEqual(self.status(result, "staging")[stage.name], "hold")
                self.assertEqual(self.snapshot(cache), before)
                cache.clear_pending(node)

    def test_malformed_pending_or_report_blocks_review(self):
        cache, first, _, _, _ = self.history()
        stage = cache.start_stage()
        self.age(stage)
        marker = cache.pending / "unknown.json"
        for content in (b"{", b"\xff", b'{"node":"unknown","key":"bad"}'):
            with self.subTest(content=content):
                marker.write_bytes(content)
                result = retention_plan(self.project())
                self.assertEqual(result["review_bytes"], 0)
                self.assertEqual(self.status(result, "objects")[first], "hold")
                self.assertEqual(self.status(result, "staging")[stage.name], "hold")
                self.assertIn("Pending metadata", result["blockers"][0])
        marker.unlink()
        report = cache.report.read_bytes()
        for content in (b"{", b"\xff", None):
            with self.subTest(report=content):
                if content is None:
                    cache.report.unlink()
                else:
                    cache.report.write_bytes(content)
                result = retention_plan(self.project())
                self.assertEqual(result["review_bytes"], 0)
                self.assertEqual(self.status(result, "objects")[first], "hold")
                self.assertEqual(self.status(result, "staging")[stage.name], "hold")
                cache.report.write_bytes(report)

    def test_report_path_mismatch_and_running_report_are_held(self):
        cache, first, _, _, _ = self.history()
        original = json.loads(cache.report.read_text())
        for edit in ("mismatch", "running", "incomplete"):
            with self.subTest(edit=edit):
                report = json.loads(json.dumps(original))
                if edit == "mismatch":
                    report["nodes"][0]["outputs"]["result"] = ".shotcache/objects/" + first + "/artifacts/a.txt"
                elif edit == "running":
                    report["status"] = "running"
                else:
                    report["nodes"] = []
                cache.report.write_text(json.dumps(report))
                self.assertEqual(retention_plan(self.project())["review_bytes"], 0)
        # Native report paths from either Windows or POSIX remain protected.
        original["nodes"][0]["outputs"]["result"] = original["nodes"][0]["outputs"]["result"].replace("/", "\\")
        cache.report.write_text(json.dumps(original))
        self.assertEqual(retention_plan(self.project())["blockers"], [])

    def test_unresolved_current_dependency_or_missing_source_blocks_review(self):
        cache, first, _, _, _ = self.history()
        self.spec["nodes"]["b"]["needs"] = ["a"]
        self.source.write_text("uncached")
        result = retention_plan(self.project())
        self.assertIn("unresolved", result["blockers"][0])
        self.assertEqual(result["review_bytes"], 0)
        self.assertEqual(self.status(result, "objects")[first], "hold")
        self.source.unlink()
        result = retention_plan(self.project())
        self.assertIn("unavailable", result["blockers"][0])
        self.assertEqual(result["review_bytes"], 0)

    @unittest.skipIf(os.name == "nt", "Windows symlink permissions vary")
    def test_linked_entries_and_metadata_never_become_candidates(self):
        cache, first, _, _, _ = self.history()
        external = self.root / "external.txt"
        external.write_bytes(b"must survive")
        stage = cache.start_stage()
        (stage / "link").symlink_to(external)
        path = cache.artifact(first, "a.txt")
        path.unlink()
        os.link(external, path)
        result = retention_plan(self.project())
        self.assertEqual(result["review_bytes"], 0)
        self.assertEqual(self.status(result, "objects")[first], "skip")
        self.assertEqual(self.status(result, "staging")[stage.name], "skip")
        self.assertEqual(external.read_bytes(), b"must survive")
        self.assertTrue((stage / "link").is_symlink())
        cache.report.unlink()
        cache.report.symlink_to(external)
        self.assertEqual(retention_plan(self.project())["review_bytes"], 0)
        self.assertEqual(external.read_bytes(), b"must survive")

    def test_linked_or_unrecognized_pending_metadata_blocks_review(self):
        cache, first, _, _, _ = self.history()
        cache.mark_pending(first, "a", "client", "prompt")
        marker = cache.pending / "a.json"
        linked = self.root / "linked-marker"
        os.link(marker, linked)
        before = linked.read_bytes()
        result = retention_plan(self.project())
        self.assertEqual(result["review_bytes"], 0)
        self.assertIn("Pending metadata", result["blockers"][0])
        self.assertEqual(linked.read_bytes(), before)
        marker.unlink()
        unexpected = cache.pending / ".tmp-recovery"
        unexpected.write_text("not a committed receipt")
        result = retention_plan(self.project())
        self.assertEqual(result["review_bytes"], 0)
        self.assertTrue(unexpected.exists())

    def test_unrecognized_and_incomplete_objects_and_quarantine(self):
        cache, _, _, _, _ = self.history()
        unknown = cache.objects / "user-data"
        unknown.mkdir()
        (unknown / "do-not-touch").write_text("keep")
        incomplete = cache.objects / ("a" * 64)
        incomplete.mkdir()
        (incomplete / "partial").write_bytes(b"incomplete")
        quarantine = cache.quarantine / "unrelated"
        quarantine.mkdir()
        (quarantine / "keep").write_text("leave quarantine alone")
        for path in (unknown, incomplete, quarantine):
            self.age(path)
        before = self.snapshot(cache)
        result = retention_plan(self.project())
        statuses = self.status(result, "objects")
        self.assertEqual(statuses[unknown.name], "skip")
        self.assertEqual(statuses[incomplete.name], "skip")
        self.assertNotIn("quarantine", result)
        self.assertEqual(self.snapshot(cache), before)

    def test_lock_and_hardlinked_lock_guard(self):
        cache, _, _, _, _ = self.history()
        with cache.lock(), self.assertRaisesRegex(ShotCacheError, "Another build"):
            retention_plan(self.project())
        lock = cache.root / "run.lock"
        alias = self.root / "lock-alias"
        os.link(lock, alias)
        before = alias.read_bytes()
        with self.assertRaisesRegex(ShotCacheError, "Unsafe cache lock"):
            retention_plan(self.project())
        self.assertEqual(alias.read_bytes(), before)

    def test_cli_json_text_and_no_apply_option(self):
        cache, first, second, _, _ = self.history()
        self.source.write_text("first")
        project = self.project()
        before = self.snapshot(cache)
        args = [sys.executable, "-m", "shotcache", "retention-plan", "-f", str(project.manifest)]
        proc = subprocess.run(args + ["--json"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result["advisory_only"])
        self.assertEqual(self.status(result, "objects")[second], "review")
        self.assertEqual(self.status(result, "objects")[first], "keep")
        proc = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("nothing will be deleted", proc.stdout)
        proc = subprocess.run(args + ["--apply"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        proc = subprocess.run(args + ["--older-than-days", "0"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.snapshot(cache), before)
