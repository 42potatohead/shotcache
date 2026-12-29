"""Read-only, loopback dashboard. No remote requests or build controls."""
from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .model import ShotCacheError, load_project, require
from .storage import Cache


def snapshot(manifest: Path) -> dict:
    project = load_project(manifest)
    try:
        report = Cache(project.root).load_report()
    except (ShotCacheError, OSError, TypeError, ValueError):
        report = {}
    rows = {row["node"]: row for row in report.get("nodes", [])}
    nodes = []
    for key in project.order:
        node = project.nodes[key]
        row = rows.get(key, {})
        nodes.append({"id": key, "needs": list(node.needs), "type": node.action["type"],
                      "status": row.get("status", "WAIT"),
                      "reason": str(row.get("reason", ""))[:2000],
                      "seconds": row.get("seconds"),
                      "resources": node.resources})
    return {"status": report.get("status", "not run"), "elapsed_seconds": report.get("elapsed_seconds"),
            "nodes": nodes}


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ShotCache / local build</title><style>
:root{color-scheme:light;font:15px system-ui,sans-serif;color:#202422;background:#f7f5ef}
body{max-width:1150px;margin:0 auto;padding:34px 24px}h1{font-size:38px;letter-spacing:-2px;margin:10px 0}small{color:#626965}header{border-bottom:1px solid #c9cec7;padding-bottom:18px}
.controls{display:flex;gap:10px;flex-wrap:wrap;margin:22px 0}input,select,button{font:inherit;padding:10px;border:1px solid #afb8ae;background:white;color:#202422;border-radius:3px}
input{flex:1;min-width:180px}button{cursor:pointer}.summary{display:flex;gap:24px;flex-wrap:wrap;margin:18px 0}.summary b{font-family:monospace;font-size:20px}.graph{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}
.node{padding:10px;border:1px solid #c9cec7;max-width:250px;text-align:left;overflow-wrap:anywhere;background:#fff}.node[data-status=HIT]{background:#dce7df}.node[data-status=BUILT]{border-color:#b84f2e}.node[data-status=FAILED]{background:#f4d9d1}.node[data-status=running]{background:#e3e8fa}
table{border-collapse:collapse;width:100%;text-align:left}td,th{padding:10px;border-bottom:1px solid #d3d7d0;overflow-wrap:anywhere}th{font-size:12px;text-transform:uppercase;color:#626965}td:nth-child(1),td:nth-child(3){font-family:monospace}#detail{background:white;padding:14px;border-left:3px solid #28533a;white-space:pre-wrap;overflow-wrap:anywhere}#error{color:#b84f2e}
@media(max-width:700px){body{padding:18px}table{font-size:12px}td,th{padding:6px}}
</style><body><header><small>LOCAL / READ-ONLY</small><h1>ShotCache</h1><div id="summary" class="summary"></div><small id="stamp"></small></header>
<div class="controls"><input id="search" placeholder="Filter nodes or action types" aria-label="Filter nodes"><select id="status" aria-label="Filter status"><option value="">All statuses</option><option>HIT</option><option>BUILT</option><option>FAILED</option><option>running</option><option>WAIT</option></select><button id="refresh">Refresh</button></div>
<p id="error" role="status"></p><h2>Dependencies</h2><div id="graph" class="graph"></div><pre id="detail">Select a node to inspect its prerequisites and latest build result.</pre>
<h2>Latest build</h2><table><thead><tr><th>Node</th><th>Action</th><th>Status</th><th>Prerequisites</th><th>Reason</th><th>Seconds</th></tr></thead><tbody id="rows"></tbody></table>
<script src="app.js"></script></body></html>"""

SCRIPT = r"""'use strict';
let data={nodes:[]}, selected=null;
const $=id=>document.getElementById(id);
function element(tag,text){const a=document.createElement(tag);a.textContent=text;return a}
function render(){
 const filter=$('search').value.toLowerCase(), status=$('status').value;
 const nodes=data.nodes.filter(n=>(n.id+' '+n.type).toLowerCase().includes(filter)&&(!status||n.status===status));
 const counts={};for(const n of data.nodes)counts[n.status]=(counts[n.status]||0)+1;
 $('summary').replaceChildren(element('b',data.status||'not run'),...Object.entries(counts).map(([k,v])=>element('b',v+' '+k)));
 $('graph').replaceChildren();$('rows').replaceChildren();
 for(const n of nodes){
  const b=element('button',n.id+' · '+n.status+(n.needs.length?' ← '+n.needs.join(', '):''));
  b.className='node';b.dataset.status=n.status;b.onclick=()=>{selected=n.id;renderDetail()};$('graph').append(b);
  const tr=document.createElement('tr');for(const value of [n.id,n.type,n.status,n.needs.join(', ')||'—',n.reason||'—',n.seconds??'—'])tr.append(element('td',String(value)));$('rows').append(tr);
 }
 renderDetail();
}
function renderDetail(){const n=data.nodes.find(x=>x.id===selected);if(!n)return;
 $('detail').textContent=n.id+' / '+n.type+'\nStatus: '+n.status+'\nPrerequisites: '+(n.needs.join(', ')||'none')+'\nConsumers: '+(data.nodes.filter(x=>x.needs.includes(n.id)).map(x=>x.id).join(', ')||'none')+'\nReason: '+(n.reason||'—')+'\nDeclared resources: '+JSON.stringify(n.resources);}
let busy=false;
async function update(){if(busy)return;busy=true;try{const response=await fetch('state.json',{cache:'no-store'});if(!response.ok)throw Error('Snapshot unavailable');data=await response.json();$('error').textContent='';$('stamp').textContent='Updated '+new Date().toLocaleTimeString();render()}catch(e){$('error').textContent='Waiting for a readable project snapshot.'}finally{busy=false}}
$('search').oninput=render;$('status').onchange=render;$('refresh').onclick=update;update();setInterval(update,1500);
"""


def make_server(manifest: Path, port: int = 0):
    require(type(port) is int and 0 <= port <= 65535, "Invalid dashboard port.")
    manifest = manifest.resolve(strict=True)
    load_project(manifest)
    token = secrets.token_urlsafe(24)
    prefix = "/" + token + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, data, mime):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.reply(403, b"Forbidden", "text/plain")
            if self.path == prefix:
                return self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
            if self.path == prefix + "app.js":
                return self.reply(200, SCRIPT.encode(), "text/javascript; charset=utf-8")
            if self.path == prefix + "state.json":
                try:
                    data = json.dumps(snapshot(manifest), ensure_ascii=True, allow_nan=False).encode()
                except (ShotCacheError, OSError, TypeError, ValueError):
                    return self.reply(409, b'{"error":"Snapshot unavailable"}', "application/json")
                return self.reply(200, data, "application/json")
            return self.reply(404, b"Not found", "text/plain")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return server, f"http://127.0.0.1:{server.server_port}{prefix}"


def serve(manifest: Path, port: int = 0) -> None:
    server, url = make_server(manifest, port)
    print(f"Read-only dashboard: {url}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
