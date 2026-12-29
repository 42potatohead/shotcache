import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from shotcache.dashboard import make_server, snapshot
from shotcache.storage import Cache, atomic_json


class DashboardTests(unittest.TestCase):
    def test_read_only_live_report_and_host_guard(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); manifest=root/"shotcache.json"
            manifest.write_text(json.dumps({"version":1,"nodes":{"a":{"outputs":{"x":"x"},"action":{"type":"command","argv":["python","secret-value"]}},
                         "b":{"needs":["a"],"outputs":{"x":"x"},"action":{"type":"command","argv":["python"]}}}}))
            self.assertEqual(snapshot(manifest)["nodes"][1]["needs"],["a"])
            self.assertFalse((root/".shotcache").exists())
            server,url=make_server(manifest)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                self.assertIn(b"ShotCache",urlopen(url).read())
                self.assertIn(b"setInterval",urlopen(url+"app.js").read())
                data=urlopen(url+"state.json").read()
                self.assertNotIn(b"secret-value",data)
                self.assertEqual(json.loads(data)["nodes"][0]["status"],"WAIT")
                cache=Cache(root,create=True)
                atomic_json(cache.report,{"schema":1,"status":"running","nodes":[{"node":"a","status":"running"}],"elapsed_seconds":1,"selected":["a","b"]})
                self.assertEqual(json.load(urlopen(url+"state.json"))["nodes"][0]["status"],"running")
                for req in [Request(url+"state.json",headers={"Host":"evil.example"}),Request(url+"../state.json"),Request(url+"state.json",method="POST")]:
                    with self.assertRaises(HTTPError): urlopen(req)
            finally:
                server.shutdown();server.server_close(); thread.join()
