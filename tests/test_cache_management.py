import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from shotcache.cache_management import evict, pack, unpack
from shotcache.engine import run
from shotcache.model import ShotCacheError, load_project
import test_retention


class CacheManagementTests(unittest.TestCase):
    def test_eviction_keeps_current_and_reported_objects(self):
        fixture = test_retention.RetentionTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        cache, first, second, third, other = fixture.history()
        fixture.source.write_text("first")
        project=fixture.project()
        dry=evict(project,max_bytes=0)
        self.assertEqual({x["key"] for x in dry["entries"]},{second})
        self.assertTrue((cache.objects/second).exists())
        applied=evict(project,max_bytes=0,apply=True)
        self.assertEqual(applied["entries"],dry["entries"])
        self.assertFalse((cache.objects/second).exists())
        for key in (first,third,other): self.assertTrue((cache.objects/key).exists())

    def test_verified_portable_transfer_and_corruption(self):
        fixture=test_retention.RetentionTest();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.build()
        project=fixture.project()
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);bundle=root/"bundle";target=root/"target";target.mkdir()
            for filename in ("shotcache.json","source.txt","other.txt","copy.py"):
                shutil.copyfile(project.root/filename,target/filename)
            self.assertEqual(pack(project,bundle)["objects"],2)
            dest=load_project(target/"shotcache.json")
            self.assertEqual(unpack(dest,bundle)["imported"],2)
            self.assertEqual(unpack(dest,bundle)["already_present"],2)
            self.assertEqual([x["status"] for x in run(dest,allow_commands=True)["nodes"]],["HIT","HIT"])
            artifact=next((bundle/".shotcache"/"objects").glob("*/artifacts/*"))
            artifact.write_bytes(b"corrupt")
            with self.assertRaises(ShotCacheError): unpack(dest,bundle)
