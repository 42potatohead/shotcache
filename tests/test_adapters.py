import json
import sys
import tempfile
import unittest
from pathlib import Path

from shotcache.engine import plan, run
from shotcache.model import ShotCacheError, load_project


SCRIPT = """import json, sys, pathlib
r=json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
assert r['protocol']==1
text=pathlib.Path(r['inputs']['text']).read_text(encoding='utf-8')
pathlib.Path(r['outputs']['result']).write_text(text+r['config']['suffix'],encoding='utf-8')
"""


class AdapterTests(unittest.TestCase):
    def test_real_external_adapter_cache_and_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'adapter.py').write_text(SCRIPT,encoding='utf-8')
            (p/'input.txt').write_text('hello',encoding='utf-8')
            spec={'version':1,'nodes':{'voice':{'inputs':{'script':'adapter.py','text':'input.txt'},
                  'outputs':{'result':'result.txt'},'action':{'type':'adapter','executable':sys.executable,
                  'script':'script','runtime':'adapter-v1','config':{'suffix':'!'}}}}}
            f=p/'shotcache.json';f.write_text(json.dumps(spec),encoding='utf-8')
            project=load_project(f)
            self.assertEqual(plan(project)[0]['status'],'BUILD')
            with self.assertRaises(ShotCacheError): run(project,allow_commands=True)
            result=run(project,allow_adapters=True)
            self.assertEqual(result['status'],'success')
            self.assertEqual(result['nodes'][0]['status'],'BUILT')
            self.assertEqual((p/result['nodes'][0]['outputs']['result']).read_text(),'hello!')
            self.assertEqual(run(project,allow_adapters=True,jobs=2)['nodes'][0]['status'],'HIT')
            spec['nodes']['voice']['action']['config']['suffix']='?'
            f.write_text(json.dumps(spec),encoding='utf-8')
            self.assertEqual(run(load_project(f),allow_adapters=True)['nodes'][0]['status'],'BUILT')
            (p/'adapter.py').write_text('raise SystemExit(1)',encoding='utf-8')
            result=run(load_project(f),allow_adapters=True)
            self.assertEqual(result['status'],'failed')
            self.assertEqual(result['nodes'][0]['status'],'FAILED')
