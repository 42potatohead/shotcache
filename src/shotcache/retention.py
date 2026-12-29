"""Conservative, advisory-only review of old cache storage."""
from __future__ import annotations

import contextlib
import math
import re
import stat
import time
from pathlib import Path

from .engine import plan
from .model import NAME, Node, Project, ShotCacheError, name, relative, require
from .storage import Cache, _read_json, unsafe_link

_KEY = re.compile(r"[0-9a-f]{64}\Z")
_STAGE = re.compile(r"stage-[a-z0-9_]{8}\Z")


def _key(value: object) -> bool:
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _regular(path: Path) -> bool:
    if unsafe_link(path):
        return False
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _scan(path: Path) -> dict:
    """Logical bytes and newest modification time; never walk linked files."""
    size = 0
    newest = 0.0
    unsafe = False
    stack = [path]
    while stack:
        item = stack.pop()
        if unsafe_link(item):
            unsafe = True
            continue
        info = item.lstat()
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            unsafe = True
            continue
        newest = max(newest, info.st_mtime)
        if stat.S_ISDIR(info.st_mode):
            stack.extend(item.iterdir())
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            size += info.st_size
        else:
            unsafe = True
    return {"name": path.name, "bytes": size, "unsafe": unsafe, "newest_mtime": newest}


def _pending(cache: Cache) -> set[str]:
    keys = set()
    if not cache.pending.exists():
        return keys
    for path in cache.pending.iterdir():
        require(path.suffix == ".json" and NAME.fullmatch(path.stem) is not None
                and _regular(path), "Unrecognized or unsafe pending receipt.")
        name(path.stem, "pending node")
        marker = _read_json(path)
        require(isinstance(marker, dict) and set(marker) == {"node", "key", "client_id", "prompt_id"}
                and marker["node"] == path.stem and _key(marker["key"])
                and isinstance(marker["client_id"], str) and bool(marker["client_id"])
                and (marker["prompt_id"] is None or
                     isinstance(marker["prompt_id"], str) and bool(marker["prompt_id"])),
                "Invalid pending receipt.")
        keys.add(marker["key"])
    return keys


def _reported_keys(cache: Cache) -> tuple[set[str], bool]:
    require(_regular(cache.report), "Missing or unsafe last-run report.")
    report = cache.load_report()
    require(type(report["schema"]) is int and report["status"] in
            {"running", "success", "failed", "interrupted"}, "Invalid last-run status.")
    selected = report.get("selected")
    if not isinstance(selected, list) or not selected:
        raise ShotCacheError("Invalid last-run selection.")
    selected = [name(value, "selected node") for value in selected]
    require(len({value.casefold() for value in selected}) == len(selected), "Duplicate last-run selection.")
    require([row["node"] for row in report["nodes"]] == selected[:len(report["nodes"])],
            "Last-run nodes do not match the selected sequence.")
    if report["status"] == "success":
        require(len(report["nodes"]) == len(selected)
                and all(row["status"] in {"HIT", "BUILT"} for row in report["nodes"]),
                "Incomplete successful last-run report.")
    keys = set()
    seen = set()
    for row in report["nodes"]:
        node = name(row["node"], "reported node")
        require(node.casefold() not in seen, "Duplicate last-run node.")
        seen.add(node.casefold())
        status = row["status"]
        require(status in {"running", "BUILT", "HIT", "FAILED"}, "Invalid last-run node status.")
        if "key" in row:
            require(_key(row["key"]), "Invalid last-run key.")
            keys.add(row["key"])
        if status in {"BUILT", "HIT"} or row.get("outputs"):
            outputs = row.get("outputs")
            hashes = row.get("hashes")
            require(_key(row.get("key")) and isinstance(outputs, dict) and bool(outputs)
                    and isinstance(hashes, dict) and hashes.keys() == outputs.keys(),
                    "Incomplete last-run artifact references.")
            prefix = f".shotcache/objects/{row['key']}/artifacts/"
            for label, filename in outputs.items():
                name(label, "reported output")
                require(isinstance(filename, str) and _key(hashes[label]), "Invalid reported artifact.")
                # Reports use the native path separator. Check the whole
                # reference, not a basename extracted from an arbitrary path.
                path = filename.replace("\\", "/")
                require(path.startswith(prefix), "Invalid report output path.")
                tail = relative(path[len(prefix):], "reported output path")
                require("/" not in tail, "Invalid report output filename.")
    return keys, report["status"] == "running"


def _verified_object(cache: Cache, path: Path) -> bool:
    """Only label complete, hash-verified historical objects for review."""
    try:
        require(not unsafe_link(path) and _regular(path / "receipt.json")
                and {p.name for p in path.iterdir()} == {"receipt.json", "artifacts"},
                "Unknown files in cache object.")
        receipt = _read_json(path / "receipt.json")
        require(isinstance(receipt, dict) and set(receipt) == {"key", "files", "hashes"}
                and receipt["key"] == path.name, "Invalid receipt.")
        outputs, hashes = receipt["files"], receipt["hashes"]
        require(isinstance(outputs, dict) and bool(outputs) and isinstance(hashes, dict)
                and hashes.keys() == outputs.keys(), "Invalid receipt files or hashes.")
        for label, filename in outputs.items():
            name(label, "receipt output")
            relative(filename, "receipt filename")
            require("/" not in filename and _key(hashes[label]), "Invalid receipt artifact.")
        require(len({v.casefold() for v in outputs.values()}) == len(outputs)
                and len({k.casefold() for k in outputs}) == len(outputs), "Duplicate receipt outputs.")
        artifacts = path / "artifacts"
        require(not unsafe_link(artifacts) and artifacts.is_dir()
                and {p.name for p in artifacts.iterdir()} == set(outputs.values()),
                "Unrecognized artifact files.")
        node = Node("retention", (), {}, outputs, {})
        return cache.inspect(node, path.name)[0] is not None
    except (ShotCacheError, OSError, ValueError, TypeError):
        return False


def retention_plan(project: Project, *, older_than_days: int = 30, _already_locked: bool = False) -> dict:
    """List review candidates, not a deletion plan or guarantee of safe eviction.

    No actions, remote calls or artifact changes. Report and manifest keys are
    protected, but other manifests and future recipes are not tracked.
    """
    require(type(older_than_days) is int and 1 <= older_than_days <= 36500,
            "Retention age must be between 1 and 36500 days.")
    cache = Cache(project.root)
    result: dict = {"schema": 1, "advisory_only": True, "older_than_days": older_than_days,
                    "blockers": [], "protected_keys": [], "objects": [], "staging": [],
                    "review_bytes": 0}
    if not cache.root.exists():
        return result
    # Don't open a pre-existing nonregular or linked lock file.
    lock = cache.root / "run.lock"
    require(not unsafe_link(lock) and (not lock.exists() or _regular(lock)), "Unsafe cache lock.")
    cutoff = time.time() - older_than_days * 86400
    with (contextlib.nullcontext() if _already_locked else cache.lock()):
        groups = {group: [_scan(p) for p in sorted(directory.iterdir())] if directory.exists() else []
                  for group, directory in (("objects", cache.objects), ("staging", cache.staging))}
        blockers = result["blockers"]
        protected = set()
        try:
            keys = _pending(cache)
            protected.update(keys)
            # A pending receipt doesn't identify the stage or all original
            # prerequisite objects. Even an orphaned receipt blocks review.
            if keys:
                blockers.append("Pending work exists; retain all objects and staging.")
        except (ShotCacheError, OSError, ValueError, TypeError):
            blockers.append("Pending metadata is invalid or unreadable; retain all objects and staging.")
        try:
            keys, running = _reported_keys(cache)
            protected.update(keys)
            if running:
                blockers.append("Last run is marked running; retain all objects and staging.")
        except (ShotCacheError, OSError, ValueError, TypeError):
            blockers.append("Last-run report is missing, invalid or unreadable; retain all objects and staging.")
        if any(item["unsafe"] for item in groups["objects"]):
            blockers.append("Unsafe object entries; current recipe keys cannot be reliably verified.")
        # Never let the normal planning routine read unsafe object or recovery
        # metadata. Running it only here also makes missing inputs/tools a hold.
        if not blockers:
            try:
                rows = plan(project)
                protected.update(row["key"] for row in rows if _key(row.get("key")))
                if any(not _key(row.get("key")) for row in rows):
                    blockers.append("Some current recipe keys are unresolved; retain all objects and staging.")
            except (ShotCacheError, OSError, ValueError, TypeError):
                blockers.append("Current recipe keys are unavailable; retain all objects and staging.")
        result["protected_keys"] = sorted(protected)
        for group, entries in groups.items():
            for item in entries:
                path = getattr(cache, group) / item["name"]
                recognized = (_KEY if group == "objects" else _STAGE).fullmatch(item["name"])
                if item["unsafe"] or not recognized or not path.is_dir():
                    status, reason = "skip", "unsafe or unrecognized entry"
                elif group == "objects" and item["name"] in protected:
                    status, reason = "keep", "referenced by current or recorded work"
                elif blockers:
                    status, reason = "hold", "protection could not be established"
                elif not math.isfinite(item["newest_mtime"]) or item["newest_mtime"] > cutoff:
                    status, reason = "keep", "recently modified"
                elif group == "objects" and not _verified_object(cache, path):
                    status, reason = "skip", "not a verified complete object"
                else:
                    status, reason = "review", ("historical object not referenced by this snapshot" if group == "objects"
                                                else "old stage; verify no detached action still uses it")
                    result["review_bytes"] += item["bytes"]
                item.update(status=status, reason=reason)
            result[group] = entries
    return result
