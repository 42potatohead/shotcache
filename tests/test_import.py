import json
import tempfile
import unittest
from pathlib import Path

from shotcache.cli import main
from shotcache.model import ShotCacheError, load_project
from shotcache.workflows import bind_workflow, import_workflow, load_workflow


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "api.json"
        self.graph = {
            "1": {"class_type": "CLIPTextEncode", "inputs": {"text": "café\r\n", "clip": ["4", 0]}},
            "2": {"class_type": "KSampler", "inputs": {"seed": 30}},
            "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}},
        }
        self.source.write_text(json.dumps(self.graph), encoding="utf-8")

    def test_scaffold_and_binding(self):
        result = import_workflow(self.source, self.root / "project", runtime="local-v1",
                                 shots=2, text_fields=["1:text"], seed_field="2:seed")
        project = load_project(result)
        self.assertEqual(project.order, ("shot001", "shot002"))
        self.assertEqual(load_workflow(project.root / "workflow.json"), self.graph)
        for i, node in enumerate(project.nodes.values()):
            inputs = {label: project.root / file for label, file in node.inputs.items()}
            bound = bind_workflow(load_workflow(inputs["workflow"]), node.action["bindings"], inputs)
            self.assertEqual(bound["1"]["inputs"]["text"], "café\r\n")
            self.assertEqual(bound["2"]["inputs"]["seed"], 30+i)
            self.assertEqual(bound["3"]["inputs"]["images"], ["2", 0])

    def test_invalid_and_ambiguous_are_nonwriting(self):
        target = self.root / "project"
        for opts in ({"text_fields": ["1:clip"]}, {"endpoint": "http://example.org:8188"},
                     {"output": "../bad"}, {"seed_field": "1:text"}, {"shots": 0}):
            with self.assertRaises(ShotCacheError):
                import_workflow(self.source, target, runtime="r", **opts)
            self.assertFalse(target.exists())
        self.graph["5"] = self.graph["3"]
        self.source.write_text(json.dumps(self.graph), encoding="utf-8")
        with self.assertRaises(ShotCacheError):
            import_workflow(self.source, target, runtime="r")
        self.assertFalse(target.exists())

    def test_cli_no_overwrite(self):
        dest = self.root / "project"
        args = ["comfy-import", str(self.source), str(dest), "--runtime", "pinned"]
        self.assertEqual(main(args), 0)
        data = (dest / "shotcache.json").read_bytes()
        self.assertEqual(main(args), 2)
        self.assertEqual((dest / "shotcache.json").read_bytes(), data)
