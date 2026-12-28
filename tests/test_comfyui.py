from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from shotcache.engine import plan, run
from shotcache.model import ShotCacheError, load_project


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _body(self, content, *, code=200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        self.server.posts += 1
        self.server.post_path = self.path
        self.server.payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.server.mode == "fail":
            self._body(b"error", code=500)
        elif self.server.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://192.0.2.1/")
            self.end_headers()
        else:
            self._body(b'{"prompt_id":"p1"}')

    def do_GET(self):
        path = self.path[4:] if self.path.startswith("/api/") else self.path
        if path == "/history/p1":
            if self.server.mode == "history-fail":
                self._body(b"error", code=500)
                return
            result = {"p1": {"status": {"completed": True, "status_str": "success"}, "outputs": {
                "9": {"images": [{"filename": "sample.png", "subfolder": "", "type": "output"}]}}}}
            self._body(json.dumps(result).encode())
        elif path.startswith("/view?"):
            if self.server.mode == "truncated":
                self.send_response(200)
                self.send_header("Content-Length", "1000")
                self.end_headers()
                self.wfile.write(b"partial")
            elif self.server.mode == "broken-chunk":
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"20\r\npartial")
            else:
                self._body(b"fixture-image-bytes")
        else:
            self._body(b"not found", code=404)


class ComfyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server = server
        server.posts, server.mode = 0, "success"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        (self.root / "workflow.json").write_text(json.dumps({"9": {"class_type": "SaveImage", "inputs": {}}}))
        self.spec = {"version": 1, "nodes": {"image": {"inputs": {"workflow": "workflow.json"},
                     "outputs": {"image": "result.png"}, "action": {"type": "comfyui",
                     "endpoint": f"http://127.0.0.1:{server.server_port}", "workflow": "workflow",
                     "output_node": "9", "runtime": "fixture-server-model-sha256", "timeout": 2}}}}

    def project(self):
        file = self.root / "shotcache.json"
        file.write_text(json.dumps(self.spec))
        return load_project(file)

    def test_opt_in_and_cache(self):
        p = self.project()
        self.assertEqual(plan(p)[0]["status"], "BUILD")
        self.assertEqual(self.server.posts, 0)
        with self.assertRaisesRegex(ShotCacheError, "allow-comfyui"):
            run(p)
        self.assertEqual(self.server.posts, 0)
        report = run(p, allow_comfyui=True)
        self.assertEqual(report["status"], "success")
        self.assertEqual(self.server.posts, 1)
        self.assertEqual((self.root / report["nodes"][0]["outputs"]["image"]).read_bytes(), b"fixture-image-bytes")
        self.assertEqual(run(p, allow_comfyui=True)["nodes"][0]["status"], "HIT")
        self.assertEqual(self.server.posts, 1)

    def test_failed_submission_blocks_retry_even_after_recipe_change(self):
        self.server.mode = "fail"
        p = self.project()
        self.assertEqual(run(p, allow_comfyui=True)["status"], "failed")
        self.assertEqual(self.server.posts, 1)
        self.spec["nodes"]["image"]["action"]["runtime"] = "changed"
        p = self.project()
        self.assertEqual(plan(p)[0]["status"], "BLOCKED")
        self.assertEqual(run(p, allow_comfyui=True)["status"], "failed")
        self.assertEqual(self.server.posts, 1)
        self.server.mode = "success"
        self.assertEqual(run(p, allow_comfyui=True, retry_ambiguous=["image"])["status"], "success")
        self.assertEqual(self.server.posts, 2)

    def test_acknowledged_prompt_id_preserved_when_collection_fails(self):
        self.server.mode = "history-fail"
        project = self.project()
        self.assertEqual(run(project, allow_comfyui=True)["status"], "failed")
        marker = json.loads((self.root / ".shotcache" / "pending" / "image.json").read_text())
        self.assertEqual(marker["prompt_id"], "p1")
        self.assertEqual(plan(project)[0]["status"], "BLOCKED")
        self.assertEqual(self.server.posts, 1)

    def test_resume_acknowledged_job_without_resubmitting(self):
        self.server.mode = "history-fail"
        project = self.project()
        self.assertEqual(run(project, allow_comfyui=True)["status"], "failed")
        self.assertIn("--resume-pending image", plan(project)[0]["reason"])
        marker = self.root / ".shotcache/pending/image.json"
        before = marker.read_bytes()
        # Collection can fail again without overwriting the prompt receipt.
        self.assertEqual(run(project, allow_comfyui=True, resume_pending=["image"])["status"], "failed")
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(self.server.posts, 1)
        self.server.mode = "success"
        result = subprocess.run([sys.executable, "-m", "shotcache", "run", "-f",
                                 str(project.manifest), "--allow-comfyui", "--resume-pending", "image", "--json"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["nodes"][0]["status"], "BUILT")
        self.assertEqual((self.root / report["nodes"][0]["outputs"]["image"]).read_bytes(), b"fixture-image-bytes")
        self.assertFalse(marker.exists())
        self.assertEqual(run(project, allow_comfyui=True)["nodes"][0]["status"], "HIT")
        self.assertEqual(self.server.posts, 1)

    def test_resume_never_falls_back_to_submission(self):
        p = self.project()
        self.assertEqual(run(p, allow_comfyui=True, resume_pending=["image"])["status"], "failed")
        self.assertEqual(self.server.posts, 0)
        self.server.mode = "fail"
        self.assertEqual(run(p, allow_comfyui=True)["status"], "failed")
        self.assertEqual(run(p, allow_comfyui=True, resume_pending=["image"])["status"], "failed")
        self.assertEqual(self.server.posts, 1)

    def test_resume_rejects_changed_recipe(self):
        self.server.mode = "history-fail"
        self.assertEqual(run(self.project(), allow_comfyui=True)["status"], "failed")
        marker = self.root / ".shotcache/pending/image.json"
        before = marker.read_bytes()
        self.spec["nodes"]["image"]["action"]["runtime"] = "different"
        p = self.project()
        self.server.mode = "success"
        result = run(p, allow_comfyui=True, resume_pending=["image"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("current recipe", result["error"])
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(self.server.posts, 1)

    def test_resume_requires_opt_in_and_excludes_resubmission(self):
        p = self.project()
        with self.assertRaisesRegex(ShotCacheError, "requires --allow-comfyui"):
            run(p, resume_pending=["image"])
        with self.assertRaisesRegex(ShotCacheError, "Cannot resume and resubmit"):
            run(p, allow_comfyui=True, resume_pending=["image"], retry_ambiguous=["image"])
        with self.assertRaisesRegex(ShotCacheError, "selected node"):
            run(p, allow_comfyui=True, resume_pending=["unknown"])
        self.assertEqual(self.server.posts, 0)

    def test_partial_download_is_never_committed_and_can_resume(self):
        for mode in ("truncated", "broken-chunk"):
            with self.subTest(mode=mode):
                self.spec["nodes"]["image"]["action"]["runtime"] = mode
                self.server.mode = mode
                p = self.project()
                count = self.server.posts
                report = run(p, allow_comfyui=True)
                self.assertEqual(report["status"], "failed")
                self.assertEqual(plan(p)[0]["status"], "BLOCKED")
                self.assertEqual(self.server.posts, count + 1)
                self.server.mode = "success"
                report = run(p, allow_comfyui=True, resume_pending=["image"])
                self.assertEqual(report["status"], "success")
                self.assertEqual(self.server.posts, count + 1)
                self.assertEqual((self.root / report["nodes"][0]["outputs"]["image"]).read_bytes(),
                                 b"fixture-image-bytes")

    def test_modern_api_prefix(self):
        self.spec["nodes"]["image"]["action"]["endpoint"] += "/api"
        project = self.project()
        self.assertEqual(run(project, allow_comfyui=True)["status"], "success")
        self.assertEqual(self.server.post_path, "/api/prompt")
        self.assertEqual(self.server.posts, 1)
        self.assertEqual(run(project, allow_comfyui=True)["nodes"][0]["status"], "HIT")
        self.assertEqual(self.server.posts, 1)

    def test_redirect_is_not_followed(self):
        self.server.mode = "redirect"
        report = run(self.project(), allow_comfyui=True)
        self.assertEqual(report["status"], "failed")
        self.assertIn("redirected", report["error"])
        self.assertEqual(self.server.posts, 1)

    def test_remote_or_credentialed_endpoints_rejected(self):
        for endpoint in ("https://127.0.0.1:8188", "http://example.com:8188", "http://localhost:8188",
                         "http://user:pass@127.0.0.1:8188", "http://127.0.0.1:8188/api/other"):
            self.spec["nodes"]["image"]["action"]["endpoint"] = endpoint
            with self.subTest(endpoint=endpoint), self.assertRaises(ShotCacheError):
                self.project()
        self.assertEqual(self.server.posts, 0)


if __name__ == "__main__":
    unittest.main()
