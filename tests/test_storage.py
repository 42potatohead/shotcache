import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from shotcache.model import Node
from shotcache.storage import Cache


class StorageTest(unittest.TestCase):
    def test_windows_commit_flushes_writable_handles(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Cache(Path(root), create=True)
            stage = cache.start_stage()
            artifacts = stage / "artifacts"
            artifacts.mkdir()
            (artifacts / "artifact.bin").write_bytes(b"unchanged")
            node = Node("test", (), {}, {"result": "artifact.bin"}, {})
            key = "0" * 64

            def windows_fsync(fd):
                # Simulate the write-access requirement independently of host OS.
                # A zero-length write changes no data but rejects a read-only fd.
                os.write(fd, b"")
                os.fsync(fd)

            fake_os = Mock(wraps=os)
            fake_os.name = "nt"
            fake_os.fsync = windows_fsync
            # Override only the storage module, not the global host-platform flag.
            with patch("shotcache.storage.os", fake_os):
                hashes = cache.commit(node, key, stage)
            self.assertEqual(cache.inspect(node, key)[0], hashes)
            self.assertEqual(cache.artifact(key, "artifact.bin").read_bytes(), b"unchanged")

    @unittest.skipIf(os.name == "nt", "POSIX read-only fsync behavior")
    def test_posix_commit_supports_read_only_artifact(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Cache(Path(root), create=True)
            stage = cache.start_stage()
            artifacts = stage / "artifacts"
            artifacts.mkdir()
            path = artifacts / "artifact.bin"
            path.write_bytes(b"unchanged")
            path.chmod(0o444)
            node = Node("test", (), {}, {"result": "artifact.bin"}, {})
            key = "1" * 64
            hashes = cache.commit(node, key, stage)
            self.assertEqual(cache.inspect(node, key)[0], hashes)
            self.assertEqual(cache.artifact(key, "artifact.bin").read_bytes(), b"unchanged")


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = Cache(self.root, create=True)

    def test_inventory_and_prune_quarantine_only(self):
        node = Node("test", (), {}, {"result": "file.bin"}, {})
        key = "3" * 64
        for data in (b"old", b"new"):
            stage = self.cache.start_stage()
            (stage / "artifacts").mkdir()
            (stage / "artifacts/file.bin").write_bytes(data)
            self.cache.commit(node, key, stage)
        self.cache.mark_pending("4" * 64, "remote", "client", "prompt")
        staging = self.cache.start_stage()
        (staging / "partial.bin").write_bytes(b"partial")
        unknown = self.cache.quarantine / "unrecognized"
        unknown.mkdir()
        (unknown / "keep").write_bytes(b"keep")
        info = self.cache.inventory()
        self.assertEqual(info["objects"]["entries"], 1)
        self.assertEqual(info["pending"]["entries"], 1)
        self.assertEqual(info["staging"]["entries"], 1)
        self.assertEqual(info["quarantine"]["entries"], 2)
        dry = self.cache.prune_quarantine()
        self.assertEqual(len(dry["entries"]), 1)
        self.assertGreater(dry["bytes"], 3)
        self.assertEqual(self.cache.inventory(), info)
        applied = self.cache.prune_quarantine(apply=True)
        self.assertEqual(applied["entries"], dry["entries"])
        self.assertEqual(self.cache.artifact(key, "file.bin").read_bytes(), b"new")
        self.assertTrue((staging / "partial.bin").exists())
        self.assertTrue(unknown.exists())
        self.assertEqual(self.cache.read_pending("remote")["prompt_id"], "prompt")
        self.assertEqual(self.cache.prune_quarantine()["entries"], [])

    def test_empty_inventory_does_not_create_cache(self):
        root = self.root / "empty"
        root.mkdir()
        cache = Cache(root)
        self.assertEqual(sum(g["entries"] for g in cache.inventory().values()), 0)
        self.assertEqual(cache.prune_quarantine(apply=True)["entries"], [])
        self.assertFalse(cache.root.exists())

    def test_maintenance_respects_lock(self):
        from shotcache.model import ShotCacheError
        with self.cache.lock():
            with self.assertRaisesRegex(ShotCacheError, "Another build"):
                self.cache.inventory()
            with self.assertRaisesRegex(ShotCacheError, "Another build"):
                self.cache.prune_quarantine(apply=True)

    @unittest.skipIf(os.name == "nt", "Windows symlinks may require developer mode")
    def test_quarantine_symlinks_are_never_traversed_or_pruned(self):
        external = self.root / "outside"
        external.mkdir()
        (external / "precious").write_bytes(b"preserve")
        entry = self.cache.quarantine / ("a" * 64 + "-" + "b" * 32)
        entry.mkdir()
        (entry / "link").symlink_to(external, target_is_directory=True)
        self.assertEqual(self.cache.inventory()["quarantine"]["unsafe"], 1)
        self.assertEqual(self.cache.prune_quarantine(apply=True)["entries"], [])
        self.assertEqual((external / "precious").read_bytes(), b"preserve")

    def test_cache_hit_rejects_hardlinked_artifact(self):
        node = Node("test", (), {}, {"result": "file.bin"}, {})
        key = "5" * 64
        stage = self.cache.start_stage()
        (stage / "artifacts").mkdir()
        (stage / "artifacts/file.bin").write_bytes(b"content")
        self.cache.commit(node, key, stage)
        os.link(self.cache.artifact(key, "file.bin"), self.root / "external.bin")
        self.assertIsNone(self.cache.inspect(node, key)[0])
