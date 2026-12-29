"""Example external adapter using only the standard library."""
import json
import sys
from pathlib import Path

request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if request["protocol"] != 1:
    raise SystemExit("Unsupported protocol")
source = Path(request["inputs"]["text"]).read_text(encoding="utf-8")
Path(request["outputs"]["text"]).write_text(source.upper(), encoding="utf-8")
