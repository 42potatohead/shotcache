"""Project-local content-addressed cache, integrity checks and run locking."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Any

from .model import CACHE_DIR, Node, ShotCacheError, require, strict_json


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def flush_artifact(path: Path) -> None:
    # Windows implements fsync via _commit/FlushFileBuffers, which needs a
    # writable handle. POSIX can preserve support for read-only output files.
    with path.open("r+b" if os.name == "nt" else "rb") as stream:
        os.fsync(stream.fileno())


def unsafe_link(path: Path) -> bool:
    # On Windows junctions are not reported by Path.is_symlink(). Reject all
    # reparse points rather than following a directory outside the project.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def safe_file(root: Path, relative: str) -> Path:
    """Require a regular file under root; no symlinks in any component."""
    path = root
    for part in relative.split("/"):
        path = path / part
        require(not unsafe_link(path), f"Symlink not allowed: {relative}.")
    require(path.is_file(), f"Missing or non-regular input: {relative}.")
    return path


def safe_directory(path: Path, *, create: bool = False) -> Path:
    require(not unsafe_link(path), "Symlink in cache directory; refusing to follow it.")
    if create:
        path.mkdir(exist_ok=True)
    require(not path.exists() or path.is_dir(), "Cache path is not a directory.")
    return path


def atomic_json(path: Path, value: Any) -> None:
    require(not unsafe_link(path), "Symlink in cache metadata.")
    fd, temp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _read_json(path: Path) -> Any:
    require(path.is_file() and not unsafe_link(path), "Missing or unsafe cache metadata.")
    return strict_json(path.read_text(encoding="utf-8"))


class Cache:
    def __init__(self, root: Path, *, create: bool = False):
        self.root = safe_directory(root / CACHE_DIR, create=create)
        self.objects = safe_directory(self.root / "objects", create=create)
        self.staging = safe_directory(self.root / "staging", create=create)
        self.pending = safe_directory(self.root / "pending", create=create)
        self.quarantine = safe_directory(self.root / "quarantine", create=create)
        self.report = self.root / "last-run.json"

    @contextlib.contextmanager
    def lock(self) -> Generator[None, None, None]:
        path = self.root / "run.lock"
        require(not unsafe_link(path), "Symlink in cache lock.")
        with path.open("a+b") as lock:
            # OS locks release on crash; lock file itself can safely remain.
            if os.name == "nt":
                import msvcrt
                if lock.seek(0, os.SEEK_END) == 0:
                    lock.write(b"\0")
                    lock.flush()
                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise ShotCacheError("Another build is running in this project.") from exc
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                try:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise ShotCacheError("Another build is running in this project.") from exc
                try:
                    yield
                finally:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def inspect(self, node: Node, key: str) -> tuple[dict[str, str] | None, str]:
        entry = self.objects / key
        if unsafe_link(entry):
            return None, "unsafe cache object"
        if not entry.exists():
            return None, "no committed cache object"
        try:
            require(entry.is_dir(), "Invalid object directory.")
            meta = _read_json(entry / "receipt.json")
            require(isinstance(meta, dict) and meta.get("key") == key, "Invalid cache receipt.")
            require(meta.get("files") == node.outputs, "Unexpected output filenames.")
            artifacts = meta.get("hashes")
            require(isinstance(artifacts, dict) and artifacts.keys() == node.outputs.keys(),
                    "Invalid cache hashes.")
            artifact_dir = entry / "artifacts"
            require(artifact_dir.is_dir() and not unsafe_link(artifact_dir), "Unsafe artifact directory.")
            for label, filename in node.outputs.items():
                file = safe_file(artifact_dir, filename)
                require(file.stat().st_nlink == 1, "Linked cache artifact.")
                require(digest_file(file) == artifacts[label], "Artifact content changed.")
            return artifacts, "verified cached outputs"
        except (OSError, ShotCacheError, ValueError, TypeError):
            return None, "missing or corrupt cached outputs"

    def artifact(self, key: str, filename: str) -> Path:
        return self.objects / key / "artifacts" / filename

    def start_stage(self) -> Path:
        return Path(tempfile.mkdtemp(prefix="stage-", dir=self.staging))

    def commit(self, node: Node, key: str, stage: Path) -> dict[str, str]:
        artifact_dir = stage / "artifacts"
        require(artifact_dir.is_dir() and not unsafe_link(artifact_dir), "Unsafe staging artifact directory.")
        hashes = {}
        for label, filename in node.outputs.items():
            path = safe_file(artifact_dir, filename)
            # A command may hardlink to a mutable input. Reject linked outputs.
            require(path.stat().st_nlink == 1, f"{node.id}: linked output is not a standalone artifact.")
            hashes[label] = digest_file(path)
            flush_artifact(path)
        require({p.name for p in artifact_dir.iterdir()} == set(node.outputs.values()),
                f"{node.id}: unexpected files in output directory.")
        atomic_json(stage / "receipt.json", {"key": key, "files": node.outputs, "hashes": hashes})
        # Only completed artifacts/receipt are promoted. Inputs and scratch are discarded.
        for name in ("inputs", "work"):
            candidate = stage / name
            if candidate.is_dir() and not unsafe_link(candidate):
                shutil.rmtree(candidate)
            elif candidate.exists() or unsafe_link(candidate):
                candidate.unlink()
        dest = self.objects / key
        if dest.exists() or unsafe_link(dest):
            # Existing corrupted objects are moved, never followed/deleted.
            import uuid
            os.replace(dest, self.quarantine / f"{key}-{uuid.uuid4().hex}")
        os.replace(stage, dest)
        return hashes

    def read_pending(self, node_id: str) -> dict | None:
        path = self.pending / f"{node_id}.json"
        require(not unsafe_link(path), "Unsafe pending marker.")
        if not path.exists():
            return None
        marker = _read_json(path)
        require(isinstance(marker, dict) and isinstance(marker.get("key"), str)
                and marker.get("node") == node_id, "Invalid pending marker; inspect cache and server.")
        return marker

    def mark_pending(self, key: str, node_id: str, client_id: str, prompt_id: str | None = None,
                     *, kind: str | None = None, provider: str | None = None) -> None:
        marker = {"node": node_id, "key": key, "client_id": client_id, "prompt_id": prompt_id}
        if kind is not None:
            marker["kind"] = kind
        if provider is not None:
            marker["provider"] = provider
        atomic_json(self.pending / f"{node_id}.json", marker)

    def clear_pending(self, node_id: str, *, key: str | None = None) -> None:
        marker = self.read_pending(node_id)
        if marker is not None and (key is None or marker["key"] == key):
            (self.pending / f"{node_id}.json").unlink()

    def _inventory_entry(self, path: Path) -> dict:
        """Count logical file bytes without ever traversing links or special files."""
        size = files = unsafe = 0
        stack = [path]
        while stack:
            item = stack.pop()
            if unsafe_link(item):
                unsafe += 1
                continue
            info = item.lstat()
            if stat.S_ISDIR(info.st_mode):
                stack.extend(item.iterdir())
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                size += info.st_size
                files += 1
            else:
                unsafe += 1
        return {"name": path.name, "bytes": size, "files": files, "unsafe": unsafe}

    def _inventory(self) -> dict:
        groups = {}
        for group in ("objects", "staging", "pending", "quarantine"):
            directory = getattr(self, group)
            entries = [self._inventory_entry(p) for p in sorted(directory.iterdir())] if directory.exists() else []
            groups[group] = {"entries": len(entries), "bytes": sum(e["bytes"] for e in entries),
                             "unsafe": sum(e["unsafe"] for e in entries), "items": entries}
        return groups

    def inventory(self) -> dict:
        # A nonexistent cache is a read-only empty inventory; don't create it.
        if not self.root.exists():
            return self._inventory()
        with self.lock():
            return self._inventory()

    def prune_quarantine(self, *, apply: bool = False) -> dict:
        """Only prune recognized, safe quarantined objects, never live outputs."""
        def candidates() -> list[dict]:
            entries = self._inventory()["quarantine"]["items"]
            return [entry for entry in entries
                    if re.fullmatch(r"[0-9a-f]{64}-[0-9a-f]{32}", entry["name"])
                    and entry["unsafe"] == 0
                    and (self.quarantine / entry["name"]).is_dir()]

        if not self.root.exists():
            return {"applied": apply, "entries": [], "bytes": 0}
        with self.lock():
            entries = candidates()
            if apply:
                for entry in entries:
                    # Recheck before deleting; never traverse a reparse point.
                    path = self.quarantine / entry["name"]
                    require(not unsafe_link(path) and self._inventory_entry(path)["unsafe"] == 0,
                            "Quarantine entry changed; refusing to remove it.")
                    shutil.rmtree(path)
            return {"applied": apply, "entries": entries, "bytes": sum(e["bytes"] for e in entries)}

    def load_report(self) -> dict:
        report = _read_json(self.report)
        require(isinstance(report, dict) and report.get("schema") == 1
                and isinstance(report.get("nodes"), list)
                and isinstance(report.get("status"), str)
                and type(report.get("elapsed_seconds")) in (int, float)
                and report["elapsed_seconds"] >= 0,
                "Invalid last-run report.")
        for row in report["nodes"]:
            require(isinstance(row, dict) and isinstance(row.get("node"), str)
                    and isinstance(row.get("status"), str)
                    and ("seconds" not in row or type(row["seconds"]) in (int, float))
                    and isinstance(row.get("outputs", {}), dict),
                    "Invalid last-run report row.")
        return report
