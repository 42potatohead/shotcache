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
