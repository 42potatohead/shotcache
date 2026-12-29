"""DAG planning, selective execution, atomic artifact publication and reporting."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

from .actions import execute, tool_identity
from .model import Node, Project, ShotCacheError, require
from .storage import Cache, atomic_json, digest, digest_file, safe_file, unsafe_link

CACHE_SCHEMA = 1


def key_for(node: Node, inputs: dict[str, str], deps: dict[str, dict], identity: str | None) -> str:
    # Hash only declared recipe and input/dependency content, not incidental order or absolute paths.
    return digest({
        "schema": CACHE_SCHEMA, "action": node.action, "inputs": {
            k: {"path": node.inputs[k], "hash": value} for k, value in inputs.items()
        }, "outputs": node.outputs, "needs": {
            dep_id: {"files": dep["files"], "hashes": dep["hashes"]}
            for dep_id, dep in deps.items()
        }, "tool": identity,
    })


def fingerprints(node: Node, inputs: dict[str, str], deps: dict[str, dict], identity: str | None) -> dict[str, str]:
    return {
        "recipe": digest({"action": node.action, "outputs": node.outputs, "needs": node.needs}),
        "inputs": digest({k: {"path": node.inputs[k], "hash": value} for k, value in inputs.items()}),
        "dependencies": digest({k: {"hashes": v["hashes"], "files": v["files"]} for k, v in deps.items()}),
        "executable": digest(identity),
    }


def previous_rows(cache: Cache) -> dict:
    try:
        return {r["node"]: r for r in cache.load_report()["nodes"] if isinstance(r, dict) and "node" in r}
    except (ShotCacheError, OSError, TypeError):
        return {}


def explain_miss(reason: str, current: dict[str, str], prior: dict | None) -> str:
    before = prior.get("fingerprints") if prior else None
    if isinstance(before, dict):
        changes = [f"{field} changed" for field in current if before.get(field) != current[field]]
        if changes:
            return reason + "; " + ", ".join(changes)
    return reason


def input_hashes(project: Project, node: Node) -> tuple[dict[str, Path], dict[str, str]]:
    paths = {label: safe_file(project.root, value) for label, value in node.inputs.items()}
    return paths, {label: digest_file(path) for label, path in paths.items()}


def result_entry(node: Node, key: str, hashes: dict[str, str]) -> dict:
    return {"key": key, "files": node.outputs, "hashes": hashes}


def node_selection(project: Project, targets: list[str] | None) -> list[str]:
    if not targets:
        return list(project.order)
    selected = set()
    stack = list(targets)
    while stack:
        target = stack.pop()
        require(target in project.nodes, f"Unknown target: {target}.")
        if target in selected:
            continue
        selected.add(target)
        stack.extend(project.nodes[target].needs)
    return [n for n in project.order if n in selected]


def plan(project: Project, targets: list[str] | None = None) -> list[dict]:
    cache = Cache(project.root)
    available: dict[str, dict] = {}
    previous = previous_rows(cache)
    rows = []
    for node_id in node_selection(project, targets):
        node = project.nodes[node_id]
        _, inputs = input_hashes(project, node)
        identity = tool_identity(node)
        unresolved = [n for n in node.needs if n not in available]
        if unresolved:
            rows.append({"node": node_id, "status": "WAIT", "reason": "depends on rebuilt output: " + ", ".join(unresolved)})
            continue
        deps = {n: available[n] for n in node.needs}
        key = key_for(node, inputs, deps, identity)
        fingerprints_now = fingerprints(node, inputs, deps, identity)
        hashes, reason = cache.inspect(node, key)
        if hashes is not None:
            available[node_id] = result_entry(node, key, hashes)
            status = "HIT"
        elif node.action["type"] in {"comfyui", "tts.remote"} and (marker := cache.read_pending(node_id)):
            status = "BLOCKED"
            prompt_id = marker.get("prompt_id")
            if node.action["type"] == "tts.remote":
                reason = "unfinished remote TTS request; review provider usage before explicitly retrying"
            elif marker["key"] == key and isinstance(prompt_id, str) and prompt_id:
                reason = f"acknowledged ComfyUI job; collect with --resume-pending {node_id}"
            else:
                reason = "unfinished ComfyUI submission; inspect server before explicitly retrying"
        else:
            status = "BUILD"
            reason = explain_miss(reason, fingerprints_now, previous.get(node_id))
        rows.append({"node": node_id, "status": status, "key": key, "reason": reason})
    return rows


def export_artifact(project: Project, reference: str, destination: Path) -> Path:
    """Copy an up-to-date verified artifact without running any action."""
    parts = reference.split(":")
    require(len(parts) == 2 and parts[0] in project.nodes,
            "Export requires an existing NODE:OUTPUT reference.")
    node_id, label = parts
    node = project.nodes[node_id]
    require(label in node.outputs, f"{node_id}: unknown output {label}.")
    cache = Cache(project.root)
    require(cache.root.is_dir(), "No cache yet; run the target first.")
    # Resolve the parent but not the final component, so even broken destination
    # symlinks count as an existing destination rather than an overwrite.
    target = destination.parent.resolve() / destination.name
    require(target.parent.is_dir(), "Export destination directory must exist.")
    require(not target.is_relative_to(cache.root.resolve()),
            "Export destination must be outside the cache.")
    require(not target.exists() and not target.is_symlink(),
            "Export destination already exists; choose another filename.")
    with cache.lock():
        row = next(r for r in plan(project, [node_id]) if r["node"] == node_id)
        require(row["status"] == "HIT",
                f"{node_id}: no current verified artifact; run the target first.")
        key = row["key"]
        hashes, _ = cache.inspect(node, key)
        if hashes is None:
            raise ShotCacheError("Cache artifact changed during export.")
        source = cache.artifact(key, node.outputs[label])
        fd, name = tempfile.mkstemp(prefix=".shotcache-export-", dir=target.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as output, source.open("rb") as input_stream:
                shutil.copyfileobj(input_stream, output)
                output.flush()
                os.fsync(output.fileno())
            require(digest_file(temporary) == hashes[label], "Cache artifact changed during export.")
            # Publish the completed copy without a check-then-overwrite race.
            # Linking a private copy (not the cache object) keeps later edits independent.
            try:
                os.link(temporary, target)
            except FileExistsError as exc:
                raise ShotCacheError("Export destination already exists; choose another filename.") from exc
        finally:
            temporary.unlink(missing_ok=True)
    return target


def _snapshot(path: Path, target: Path, expected: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    require(digest_file(target) == expected, "Input changed while preparing action; rerun after stabilizing inputs.")
    return target


def _build_node(project: Project, cache: Cache, node: Node, paths: dict[str, Path],
                inputs: dict[str, str], deps: dict[str, dict], key: str, current: dict,
                previous: dict, allow_commands: bool, allow_comfyui: bool,
                allow_remote_tts: bool, retry: set[str], resume: set[str], allow_adapters: bool = False) -> dict:
    node_id = node.id
    hashes, reason = cache.inspect(node, key)
    if hashes is not None:
        if cache.read_pending(node_id):
            cache.clear_pending(node_id, key=key)
        current.update(status="HIT", reason=reason)
    else:
        reason = explain_miss(reason, current["fingerprints"], previous.get(node_id))
        resume_prompt_id = None
        if node.action["type"] == "comfyui":
            marker = cache.read_pending(node_id)
            if node_id in resume:
                if marker is None or marker["key"] != key:
                    raise ShotCacheError(f"{node_id}: no pending ComfyUI job for the current recipe.")
                prompt_id = marker.get("prompt_id")
                require(isinstance(prompt_id, str) and bool(prompt_id),
                        f"{node_id}: the server did not acknowledge a prompt ID; cannot resume safely.")
                resume_prompt_id = prompt_id
                reason = "collecting previously acknowledged ComfyUI job"
            elif marker:
                require(node_id in retry,
                        f"{node_id}: unresolved ComfyUI submission. Use --resume-pending {node_id} "
                        f"for an acknowledged job with the same recipe, or inspect server queue/history "
                        f"before using --retry-ambiguous {node_id} to submit again.")
        elif node.action["type"] == "tts.remote":
            require(allow_remote_tts,
                    f"{node_id}: remote TTS cache miss requires --allow-remote-tts; charges may apply.")
            marker = cache.read_pending(node_id)
            require(marker is None or node_id in retry,
                    f"{node_id}: unresolved remote TTS request; inspect provider usage before "
                    f"--retry-ambiguous {node_id} acknowledges possible duplicate charges.")
        stage = cache.start_stage()
        try:
            artifact_dir = stage / "artifacts"
            artifact_dir.mkdir()
            (stage / "work").mkdir()
            snapshot_inputs = {
                k: _snapshot(path, stage / "inputs" / "files" / k / path.name, inputs[k])
                for k, path in paths.items()
            }
            # Copy dependency bytes into staging; a user command cannot accidentally mutate committed objects
            # through a dependency placeholder. This trades disk I/O for integrity in the prototype.
            snapshot_deps = {}
            for dep_id, dep in deps.items():
                for label, filename in dep["files"].items():
                    source = cache.artifact(dep["key"], filename)
                    ref = f"{dep_id}:{label}"
                    snapshot_deps[ref] = _snapshot(
                        source, stage / "inputs" / "deps" / dep_id / filename, dep["hashes"][label])
            output_paths = {k: artifact_dir / filename for k, filename in node.outputs.items()}
            provider = node.action.get("provider")
            execute(node, stage=stage, inputs=snapshot_inputs, deps=snapshot_deps, outputs=output_paths,
                    allow_commands=allow_commands, allow_comfyui=allow_comfyui,
                    mark_submission=lambda client_id, prompt_id, key=key, node_id=node_id,
                    kind=node.action["type"], provider=provider: cache.mark_pending(
                        key, node_id, client_id, prompt_id,
                        kind=kind if kind == "tts.remote" else None,
                        provider=provider if kind == "tts.remote" else None),
                    resume_prompt_id=resume_prompt_id, allow_remote_tts=allow_remote_tts, allow_adapters=allow_adapters)
            hashes = cache.commit(node, key, stage)
            cache.clear_pending(node_id, key=key)
        finally:
            if stage.exists() and not unsafe_link(stage):
                shutil.rmtree(stage)
        current.update(status="BUILT", reason=reason)
    current["outputs"] = {label: str(cache.artifact(key, filename).relative_to(project.root))
                          for label, filename in node.outputs.items()}
    current["hashes"] = hashes
    return hashes


def run(project: Project, targets: list[str] | None = None, *, allow_commands: bool = False,
        allow_comfyui: bool = False, retry_ambiguous: list[str] | None = None,
        resume_pending: list[str] | None = None, allow_remote_tts: bool = False,
        jobs: int = 1, allow_adapters: bool = False, cpu_slots: int | None = None,
        gpu_mib: int | None = None, expensive_slots: int = 1) -> dict:
    require(type(jobs) is int and 1 <= jobs <= 32, "jobs must be an integer between 1 and 32.")
    selected = node_selection(project, targets)
    from .resources import Budget
    budget = Budget(jobs if cpu_slots is None else cpu_slots, gpu_mib, expensive_slots)
    for node_id in selected:
        budget.validate(project.nodes[node_id])
    retry = set(retry_ambiguous or [])
    require(retry <= set(selected), "--retry-ambiguous must refer to a selected node.")
    require(all(project.nodes[n].action["type"] in {"comfyui", "tts.remote"} for n in retry),
            "--retry-ambiguous is only for ComfyUI or remote TTS nodes.")
    require(allow_comfyui or not any(project.nodes[n].action["type"] == "comfyui" for n in retry),
            "--retry-ambiguous requires --allow-comfyui for ComfyUI nodes.")
    require(allow_remote_tts or not any(project.nodes[n].action["type"] == "tts.remote" for n in retry),
            "--retry-ambiguous requires --allow-remote-tts for remote TTS nodes.")
    resume = set(resume_pending or [])
    require(resume <= set(selected), "--resume-pending must refer to a selected node.")
    require(all(project.nodes[n].action["type"] == "comfyui" for n in resume),
            "--resume-pending is only for ComfyUI nodes.")
    require(not resume or allow_comfyui, "--resume-pending requires --allow-comfyui.")
    require(not resume & retry, "Cannot resume and resubmit the same node.")
    # Require opt-in even on cache hits to prevent a manifest from silently changing
    # its execution policy when a later stage is invalidated.
    for node_id in selected:
        kind = project.nodes[node_id].action["type"]
        require(kind not in {"command", "blender.frame", "piper.tts"} or allow_commands,
                f"{node_id}: {kind} actions require --allow-commands.")
        require(kind != "adapter" or allow_adapters, f"{node_id}: adapter actions require --allow-adapters.")
        require(kind != "comfyui" or allow_comfyui, f"{node_id}: ComfyUI actions require --allow-comfyui.")
    if jobs > 1:
        return _run_parallel(project, selected, jobs, allow_commands, allow_comfyui,
                             allow_remote_tts, retry, resume, allow_adapters, budget)
    cache = Cache(project.root, create=True)
    started = time.monotonic()
    report: dict[str, Any] = {"schema": 1, "status": "running", "nodes": [],
                              "elapsed_seconds": 0, "selected": selected}
    available = {}
    with cache.lock():
        previous = previous_rows(cache)
        atomic_json(cache.report, report)
        current: dict | None = None
        try:
            for node_id in selected:
                node = project.nodes[node_id]
                tick = time.monotonic()
                current = {"node": node_id, "status": "running"}
                report["nodes"].append(current)
                atomic_json(cache.report, report)
                paths, inputs = input_hashes(project, node)
                deps = {n: available[n] for n in node.needs}
                identity = tool_identity(node)
                key = key_for(node, inputs, deps, identity)
                current["key"] = key
                current["fingerprints"] = fingerprints(node, inputs, deps, identity)
                hashes = _build_node(project, cache, node, paths, inputs, deps, key, current,
                                     previous, allow_commands, allow_comfyui, allow_remote_tts,
                                     retry, resume, allow_adapters)
                available[node_id] = result_entry(node, key, hashes)
                current["seconds"] = round(time.monotonic() - tick, 6)
                report["elapsed_seconds"] = round(time.monotonic() - started, 6)
                atomic_json(cache.report, report)
                current = None
            report["status"] = "success"
        except (ShotCacheError, OSError, KeyboardInterrupt) as exc:
            report["status"] = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
            message = ("Interrupted." if isinstance(exc, KeyboardInterrupt) else
                       str(exc) if isinstance(exc, ShotCacheError) else f"Filesystem error: {exc.strerror}.")
            if current is not None:
                current.update(status="FAILED", reason=message, seconds=round(time.monotonic() - tick, 6))
            report["error"] = message
        finally:
            report["elapsed_seconds"] = round(time.monotonic() - started, 6)
            atomic_json(cache.report, report)
    return report


def _run_parallel(project: Project, selected: list[str], jobs: int,
                  allow_commands: bool, allow_comfyui: bool, allow_remote_tts: bool,
                  retry: set[str], resume: set[str], allow_adapters: bool = False, budget=None) -> dict:
    """Bound concurrent ready nodes, with one shared expensive-action slot.

    Only the scheduler writes the report and reserves keys before dispatching.
    Workers operate on private stages and immutable dependency snapshots.
    """
    cache = Cache(project.root, create=True)
    started = time.monotonic()
    report = {"schema": 1, "status": "running", "nodes": [],
              "elapsed_seconds": 0, "selected": selected, "jobs": jobs}
    available: dict[str, dict] = {}
    rows: dict[str, dict] = {}
    remaining = dict.fromkeys(selected)
    active = {}
    claimed: set[str] = set()
    from .resources import Budget
    budget = budget or Budget(jobs, None, 1)
    used = (0, 0, 0)
    report["resources"] = budget.as_dict()

    def save():
        report["nodes"] = [rows[n] for n in selected if n in rows]
        report["elapsed_seconds"] = round(time.monotonic() - started, 6)
        atomic_json(cache.report, report)

    def fail(exc, row=None, tick=None):
        interrupted = isinstance(exc, KeyboardInterrupt)
        message = ("Interrupted." if interrupted else str(exc) if isinstance(exc, ShotCacheError)
                   else f"Filesystem error: {exc.strerror}.")
        if report["status"] == "running" or interrupted:
            report.update(status="interrupted" if interrupted else "failed", error=message)
        if row is not None:
            row.update(status="FAILED", reason=message, seconds=round(time.monotonic() - tick, 6))

    def worker(node, paths, inputs, deps, key, row, tick):
        # No mutation of the scheduler's visible report row while running.
        result = dict(row)
        try:
            hashes = _build_node(project, cache, node, paths, inputs, deps, key, result,
                                 previous, allow_commands, allow_comfyui, allow_remote_tts,
                                 retry, resume, allow_adapters)
            result["seconds"] = round(time.monotonic() - tick, 6)
            return result, result_entry(node, key, hashes), None
        except (ShotCacheError, OSError, KeyboardInterrupt) as exc:
            return result, None, exc

    def harvest(done):
        nonlocal used
        # Stable order within each completion batch, independent of set iteration.
        for future in sorted(done, key=lambda f: active[f][0]):
            index, node_id, key, allocation, tick = active.pop(future)
            claimed.remove(key)
            used = tuple(u - a for u, a in zip(used, allocation))
            try:
                row, entry, exc = future.result()
            except Exception as exc:
                # Do not leave "running" or launch more work after an unexpected
                # worker error. Avoid exposing arbitrary command/provider data.
                fail(ShotCacheError(f"{node_id}: unexpected internal {type(exc).__name__}."), rows[node_id], tick)
                continue
            rows[node_id] = row
            if exc is None:
                available[node_id] = entry
            else:
                fail(exc, row, tick)

    with cache.lock():
        previous = previous_rows(cache)
        save()
        executor = ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="shotcache")
        try:
            while remaining or active:
                if report["status"] == "running":
                    for index, node_id in enumerate(selected):
                        completed = {f for f in active if f.done()}
                        if completed:
                            harvest(completed)
                            save()
                        if len(active) >= jobs or report["status"] != "running":
                            break
                        if node_id not in remaining:
                            continue
                        node = project.nodes[node_id]
                        if any(dep not in available for dep in node.needs):
                            continue
                        allocation = budget.allocation(node)
                        if not budget.fits(used, allocation):
                            continue
                        tick = time.monotonic()
                        row = {"node": node_id, "status": "running"}
                        try:
                            paths, inputs = input_hashes(project, node)
                            deps = {n: available[n] for n in node.needs}
                            identity = tool_identity(node)
                            key = key_for(node, inputs, deps, identity)
                            if key in claimed:
                                # A matching object is already being built.
                                # Wait, then inspect it instead of executing twice.
                                continue
                            row.update(key=key, fingerprints=fingerprints(node, inputs, deps, identity))
                        except (ShotCacheError, OSError) as exc:
                            rows[node_id] = row
                            fail(exc, row, tick)
                            break
                        rows[node_id] = row
                        del remaining[node_id]
                        claimed.add(key)
                        used = tuple(u + a for u, a in zip(used, allocation))
                        save()
                        future = executor.submit(worker, node, paths, inputs, deps, key, row, tick)
                        active[future] = (index, node_id, key, allocation, tick)
                if active:
                    completed, _ = wait(active, return_when=FIRST_COMPLETED)
                    harvest(completed)
                    save()
                elif report["status"] != "running":
                    break
                else:
                    require(not remaining, "No ready nodes; invalid dependency schedule.")
            if report["status"] == "running":
                report["status"] = "success"
        except (ShotCacheError, OSError, KeyboardInterrupt) as exc:
            fail(exc)
        finally:
            # Stop scheduling on failures or Ctrl-C. Wait for bounded in-flight
            # work to finish before unlocking, so no worker can publish later.
            while active:
                try:
                    completed, _ = wait(active, return_when=FIRST_COMPLETED)
                    harvest(completed)
                except KeyboardInterrupt as exc:
                    fail(exc)
            while True:
                try:
                    executor.shutdown(wait=True)
                    break
                except KeyboardInterrupt as exc:
                    fail(exc)
            save()
    return report
