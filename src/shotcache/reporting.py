"""Offline, portable last-run report and opt-in pending-job diagnostics."""
from __future__ import annotations

import urllib.parse
import urllib.request
from html import escape
from typing import Any

from .actions import NoRedirect, _json
from .engine import plan
from .model import NAME, Project, ShotCacheError
from .storage import Cache


def html_report(report: dict) -> str:
    """Render a self-contained HTML document without scripts or external assets."""
    def safe(value: Any) -> str:
        # Convert metadata to inert text, including untrusted report contents.
        return escape(str(value), quote=True)

    counts = {status: sum(row["status"] == status for row in report["nodes"])
              for status in ("BUILT", "HIT", "FAILED")}
    cards = "".join(f'<div class="metric"><span>{label}</span><strong>{count}</strong></div>'
                    for label, count in (("Built", counts["BUILT"]), ("Cache hits", counts["HIT"]),
                                         ("Failed", counts["FAILED"])))
    parts = []
    for row in report["nodes"]:
        status = row["status"]
        tone = {"BUILT": "built", "HIT": "hit", "FAILED": "failed"}.get(status, "other")
        seconds = f'{row["seconds"]:.3f}s' if "seconds" in row else "—"
        hashes = row.get("hashes")
        outputs = "".join(
            f'<li><strong>{safe(label)}</strong><code>{safe(path)}</code>'
            + (f'<small>SHA-256 {safe(hashes[label])}</small>' if isinstance(hashes, dict) and label in hashes else "")
            + "</li>" for label, path in row.get("outputs", {}).items()
        )
        parts.append(f'<tr><th scope="row">{safe(row["node"])}</th>'
                     f'<td><span class="badge {tone}">{safe(status)}</span></td>'
                     f'<td>{safe(seconds)}</td><td>{safe(row.get("reason", ""))}</td>'
                     f'<td><ul>{outputs}</ul></td></tr>')
    error = (f'<p class="error" role="alert">{safe(report["error"])}</p>' if "error" in report else "")
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>ShotCache · Last run</title>
<style>
:root{{color-scheme:dark;background:#101418;color:#eef4f2;font:16px system-ui,sans-serif}}
body{{max-width:1200px;margin:0 auto;padding:clamp(16px,4vw,48px)}}
header{{border-bottom:1px solid #34433e;padding-bottom:20px}}
.brand{{letter-spacing:.15em;color:#7de3c2;font-size:12px;font-weight:700;text-transform:uppercase}}
h1{{font-size:clamp(26px,4vw,42px);line-height:1.1;margin:10px 0 8px}}
p{{color:#b7c5c0;margin:8px 0}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:12px;margin:24px 0}}
.metric{{padding:16px;background:#1a2225;border:1px solid #34433e;border-radius:12px}}
.metric span{{display:block;color:#b7c5c0;font-size:.9rem}}
.metric strong{{font-size:2rem;display:block;margin-top:4px}}
.table-wrap{{overflow-x:auto;border:1px solid #34433e;border-radius:12px}}
table{{border-collapse:collapse;width:100%;min-width:680px;text-align:left}}
th,td{{padding:12px;vertical-align:top;border-bottom:1px solid #34433e}}
thead{{background:#1a2225;color:#b7c5c0;font-size:.9rem}}
tbody th{{max-width:180px;overflow-wrap:anywhere}}
td{{overflow-wrap:anywhere}}
tr:last-child td,tr:last-child th{{border-bottom:0}}
.badge{{font-size:.75rem;border:1px solid currentColor;padding:4px 7px;border-radius:5px;font-weight:700;white-space:nowrap}}
.hit{{color:#7de3c2}}.built{{color:#b6d5ff}}.failed,.error{{color:#ffb3b3}}.other{{color:#e6d3a4}}
ul{{list-style:none;padding:0;margin:0}}li+li{{margin-top:10px}}code,small{{display:block;overflow-wrap:anywhere;font-size:.8rem;color:#b7c5c0}}
footer{{padding-top:20px;font-size:.85rem;color:#b7c5c0}}
@media print{{:root{{color-scheme:light;background:#fff;color:#151515}}p,small,code,footer,.metric span{{color:#444}}.brand,.badge{{color:#222}}.metric,thead{{background:#f2f4f4}}.table-wrap{{overflow:visible}}table{{min-width:0}}}}
</style></head>
<body><header><div class="brand">ShotCache / Build report</div><h1>{safe(report["status"].upper())}</h1>
<p>{safe(f'{report["elapsed_seconds"]:.3f}')} seconds · {len(report["nodes"])} stages</p></header>
<div class="metrics">{cards}</div>{error}
<div class="table-wrap"><table><thead><tr><th scope="col">Stage</th><th scope="col">Status</th>
<th scope="col">Time</th><th scope="col">Reason</th><th scope="col">Artifacts</th></tr></thead>
<tbody>{''.join(parts)}</tbody></table></div>
<footer>Snapshot of the last run. This report does not revalidate artifacts or execute any actions.
Paths are project-relative; share only with trusted recipients.</footer></body></html>
"""


def _remote_status(endpoint: str, prompt_id: str) -> str:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    base = endpoint.rstrip("/")
    try:
        history = _json(opener, base + "/history/" + urllib.parse.quote(prompt_id, safe=""), timeout=10)
        if not isinstance(history, dict):
            return "unexpected_response"
        if prompt_id in history:
            job = history[prompt_id]
            if not isinstance(job, dict) or not isinstance(job.get("status"), dict):
                return "unexpected_response"
            status = job["status"]
            if status.get("completed") is True and status.get("status_str") == "success":
                return "completed"
            if status.get("status_str") in ("error", "failed"):
                return "failed"
            return "history_present"
        queue = _json(opener, base + "/queue", timeout=10)
        if not isinstance(queue, dict):
            return "unexpected_response"
        for name, state in (("queue_running", "running"), ("queue_pending", "queued")):
            entries = queue.get(name)
            if not isinstance(entries, list):
                return "unexpected_response"
            if any(isinstance(entry, list) and len(entry) > 1 and entry[1] == prompt_id for entry in entries):
                return state
        # Snapshot only: job could have completed between history and queue calls.
        return "not_found_in_snapshot"
    except (ShotCacheError, OSError):
        return "server_unavailable"


def pending_jobs(project: Project, *, check_server: bool = False) -> list[dict]:
    """List local receipts; optionally query only a matching current recipe."""
    cache = Cache(project.root)
    if not cache.pending.exists():
        return []
    queries = []
    with cache.lock():
        rows = []
        for file in sorted(cache.pending.glob("*.json")):
            node_id = file.stem
            if NAME.fullmatch(node_id) is None:
                rows.append({"node": node_id, "state": "invalid_receipt"})
                continue
            try:
                marker = cache.read_pending(node_id)
                if marker is None:
                    continue
            except (ShotCacheError, OSError):
                rows.append({"node": node_id, "state": "invalid_receipt"})
                continue
            prompt_id = marker.get("prompt_id")
            node = project.nodes.get(node_id)
            row = {"node": node_id, "state": "ambiguous"}
            if isinstance(prompt_id, str) and prompt_id:
                row["prompt_id"] = prompt_id
                row["state"] = "acknowledged"
            receipt_kind = marker.get("kind", "comfyui")
            if node is None or node.action["type"] != receipt_kind:
                row["state"] = "orphaned_receipt"
            elif receipt_kind == "tts.remote":
                row["state"] = "ambiguous"
                row["provider"] = marker.get("provider", "unknown")
                # Synchronous speech requests have no supported recovery endpoint.
                # Never check a paid provider or expose data in diagnostics.
                if check_server:
                    row["remote"] = "manual_provider_usage_check"
            elif receipt_kind != "comfyui":
                row["state"] = "orphaned_receipt"
            elif check_server and isinstance(prompt_id, str) and prompt_id:
                try:
                    current = next(r for r in plan(project, [node_id]) if r["node"] == node_id)
                except (ShotCacheError, OSError):
                    row["remote"] = "recipe_unavailable"
                else:
                    if current.get("key") != marker["key"]:
                        row["remote"] = "recipe_changed_or_unavailable"
                    elif current["status"] == "HIT":
                        row["remote"] = "cached"
                    else:
                        queries.append((row, node.action["endpoint"], prompt_id))
            rows.append(row)
    # Remote reads are snapshots, not transactions; release the build lock before
    # making potentially slow HTTP requests. Never change a receipt or submit.
    for row, endpoint, prompt_id in queries:
        row["remote"] = _remote_status(endpoint, prompt_id)
    return rows
