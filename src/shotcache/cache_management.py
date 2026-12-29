"""Explicit historical-object eviction and verified portable cache bundles."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .model import Project, load_project, require
from .retention import _key, _regular, _scan, _verified_object, retention_plan
from .storage import Cache, unsafe_link, _read_json


def _lock_checked(cache: Cache):
    lock = cache.root / "run.lock"
    require(not unsafe_link(lock) and (not lock.exists() or _regular(lock)), "Unsafe cache lock.")
    return cache.lock()


def evict(project: Project, *, max_bytes: int, older_than_days: int = 30,
          other_manifests: list[Path] | None = None, apply: bool = False) -> dict:
    """Evict only verified old unreferenced objects; never touch staging or receipts."""
    require(type(max_bytes) is int and max_bytes >= 0, "Cache budget must be nonnegative bytes.")
    require(type(older_than_days) is int and 1 <= older_than_days <= 36500, "Invalid retention age.")
    projects = [project] + [load_project(p) for p in other_manifests or []]
    require(all(p.root == project.root for p in projects), "Protected manifests must share this project root.")
    cache = Cache(project.root)
    result = {"applied": apply, "budget_bytes": max_bytes, "before_bytes": 0,
              "after_bytes": 0, "entries": [], "blocked": []}
    if not cache.root.exists():
        return result
    with _lock_checked(cache):
        plans = [retention_plan(p, older_than_days=older_than_days, _already_locked=True) for p in projects]
        size = sum(x["bytes"] for x in plans[0]["objects"])
        result["before_bytes"] = result["after_bytes"] = size
        result["blocked"] = sorted({reason for p in plans for reason in p["blockers"]})
        if result["blocked"]:
            return result
        eligible = set.intersection(*[{x["name"] for x in p["objects"] if x["status"] == "review"} for p in plans])
        candidates = sorted((x for x in plans[0]["objects"] if x["name"] in eligible),
                            key=lambda x: (x["newest_mtime"], x["name"]))
        for x in candidates:
            if result["after_bytes"] <= max_bytes:
                break
            path = cache.objects / x["name"]
            if apply:
                require(_verified_object(cache, path) and not _scan(path)["unsafe"],
                        "Object changed during eviction; stop.")
                shutil.rmtree(path)
            result["entries"].append({"key": x["name"], "bytes": x["bytes"]})
            result["after_bytes"] -= x["bytes"]
    return result


BUNDLE_MARKER = "shotcache-cache-bundle.json"


def pack(project: Project, destination: Path) -> dict:
    """Export only verified committed objects; no project inputs or pending work."""
    parent = destination.parent.resolve(strict=True)
    dest = parent / destination.name
    cache = Cache(project.root)
    require(not dest.exists() and not unsafe_link(dest) and not dest.is_relative_to(cache.root),
            "Choose a new directory outside the project cache.")
    require(cache.objects.is_dir(), "No committed cache objects.")
    keys = []
    with _lock_checked(cache):
        # Reject rather than silently copying an unverified object.
        entries = sorted(cache.objects.iterdir())
        require(all(_key(p.name) and _verified_object(cache, p) for p in entries),
                "Cache contains unverified objects; repair or quarantine them first.")
        dest.mkdir()
        bundle = Cache(dest, create=True)
        for entry in entries:
            target = bundle.objects / entry.name
            shutil.copytree(entry, target, symlinks=True)
            require(_verified_object(bundle, target), "Copied cache object failed verification.")
            keys.append(entry.name)
        with (dest / BUNDLE_MARKER).open("x", encoding="utf-8") as stream:
            json.dump({"schema": 1, "keys": keys}, stream)
    return {"objects": len(keys), "destination": str(dest)}


def unpack(project: Project, bundle_dir: Path) -> dict:
    """Import a portable bundle without replacing any existing cache object."""
    bundle_dir = bundle_dir.resolve(strict=True)
    require(bundle_dir != project.root, "Bundle and destination must differ.")
    marker = bundle_dir / BUNDLE_MARKER
    require(_regular(marker) and marker.stat().st_size <= 8 * 1024 * 1024, "Invalid bundle marker.")
    info = _read_json(marker)
    require(isinstance(info, dict) and set(info) == {"schema", "keys"} and info["schema"] == 1
            and isinstance(info["keys"], list) and len(info["keys"]) <= 100000
            and all(_key(key) for key in info["keys"]) and len(set(info["keys"])) == len(info["keys"]),
            "Invalid cache bundle.")
    source = Cache(bundle_dir)
    require(source.objects.is_dir() and set(info["keys"]) == {p.name for p in source.objects.iterdir()},
            "Bundle object listing does not match its marker.")
    target = Cache(project.root, create=True)
    imported = skipped = 0
    with _lock_checked(target):
        # Validate source and every existing destination before the first copy.
        for key in info["keys"]:
            require(_verified_object(source, source.objects / key), "Bundle contains unverified objects.")
            dest = target.objects / key
            if dest.exists() or unsafe_link(dest):
                require(_verified_object(target, dest), "Existing cache object is unsafe; refusing overwrite.")
                require(_read_json(dest / "receipt.json") == _read_json(source.objects / key / "receipt.json"),
                        "Same recipe key has different content; refusing overwrite.")
        for key in info["keys"]:
            dest = target.objects / key
            if dest.exists():
                skipped += 1
                continue
            stage = target.start_stage()
            try:
                temporary = Cache(stage, create=True)
                copied = temporary.objects / key
                shutil.copytree(source.objects / key, copied, symlinks=True)
                require(_verified_object(temporary, copied), "Copied object failed verification.")
                require(not dest.exists() and not unsafe_link(dest), "Destination object appeared during import.")
                os.rename(copied, dest)
                imported += 1
            finally:
                if not unsafe_link(stage):
                    shutil.rmtree(stage)
    return {"imported": imported, "already_present": skipped}
