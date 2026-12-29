import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from shotcache.engine import key_for, run
from shotcache.model import Node, ShotCacheError, load_project
from shotcache.resources import Budget


def project_in(root):
    spec = {"version": 1, "nodes": {
        f"job{i}": {"outputs": {"file": "out.png"}, "resources": {"cpu": 2, "gpu_mib": 3000},
                    "action": {"type": "comfyui", "endpoint": "http://127.0.0.1:8188",
                               "workflow":"workflow", "output_node":str(i), "runtime":"test"},
                    "inputs": {"workflow":"workflow.json"}}
        for i in range(4)}}
    (root / "workflow.json").write_text('{}')
    path = root / "shotcache.json"
    path.write_text(json.dumps(spec))
    return load_project(path)


class BudgetTests(unittest.TestCase):
    def test_resource_key_independent(self):
        a=Node('n',(),{},{"out":"a"}, {"type":"command","argv":["a"]})
        b=Node('n',(),{},{"out":"a"},a.action,{"cpu": 1, "gpu_mib": 2})
        self.assertEqual(key_for(a,{}, {}, None), key_for(b,{}, {}, None))

    def test_bound_cost_and_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            p=project_in(Path(d))
            current=0
            peak=0
            guard=threading.Lock()
            def execute(node, **kwargs):
                nonlocal current,peak
                with guard:
                    current+=1
                    peak=max(peak,current)
                time.sleep(.06)
                kwargs["outputs"]["file"].write_bytes(node.id.encode())
                with guard:
                    current-=1
            with patch("shotcache.engine.execute",execute):
                r=run(p,jobs=4,cpu_slots=4,gpu_mib=6000,expensive_slots=4,allow_comfyui=True)
                self.assertEqual(r["status"],"success")
                self.assertEqual(peak,2)
                self.assertEqual(run(p,jobs=4,cpu_slots=8,gpu_mib=12000,expensive_slots=4,
                                     allow_comfyui=True)["nodes"][0]["status"],"HIT")

    def test_invalid_or_unknown_resource_demand(self):
        with tempfile.TemporaryDirectory() as d:
            p=project_in(Path(d))
            for options in ({"jobs":4,"cpu_slots":1,"gpu_mib":6000},
                            {"jobs":4,"cpu_slots":4,"gpu_mib":2000},
                            {"jobs":4,"cpu_slots":4}, {"jobs":4,"expensive_slots":2}):
                with self.assertRaises(ShotCacheError):
                    run(p,allow_comfyui=True,**options)
        node=Node("n",(),{},{"out":"a"}, {"type":"command","argv":["a"]})
        self.assertEqual(Budget(4,6000,2).allocation(node),(1,6000,1))
        with self.assertRaises(ShotCacheError):
            Budget(4,0,2).validate(node)
