"""Project-local content-addressed cache, integrity checks and run locking."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Iterator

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


def safe_file(root: Path, relative: str) -> Path:
    """Require a regular file under root; no symlinks in any component."""
    path = root
    for part in relative.split("/"):
        path = path / part
        require(not path.is_symlink(), f"Symlink not allowed: {relative}.")
    require(path.is_file(), f"Missing or non-regular input: {relative}.")
    return path


def safe_directory(path: Path, *, create: bool = False) -> Path:
    require(not path.is_symlink(), "Symlink in cache directory; refusing to follow it.")
    if create:
        path.mkdir(exist_ok=True)
    require(not path.exists() or path.is_dir(), "Cache path is not a directory.")
    return path


def atomic_json(path: Path, value: Any) -> None:
    require(not path.is_symlink(), "Symlink in cache metadata.")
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
    require(path.is_file() and not path.is_symlink(), "Missing or unsafe cache metadata.")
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
    def lock(self) -> Iterator[None]:
        path = self.root / "run.lock"
        require(not path.is_symlink(), "Symlink in cache lock.")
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
        if entry.is_symlink():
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
            require(artifact_dir.is_dir() and not artifact_dir.is_symlink(), "Unsafe artifact directory.")
            for label, filename in node.outputs.items():
                file = safe_file(artifact_dir, filename)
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
        require(artifact_dir.is_dir() and not artifact_dir.is_symlink(), "Unsafe staging artifact directory.")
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
            if candidate.is_dir() and not candidate.is_symlink():
                shutil.rmtree(candidate)
            elif candidate.exists() or candidate.is_symlink():
                candidate.unlink()
        dest = self.objects / key
        if dest.exists() or dest.is_symlink():
            # Existing corrupted objects are moved, never followed/deleted.
            import uuid
            os.replace(dest, self.quarantine / f"{key}-{uuid.uuid4().hex}")
        os.replace(stage, dest)
        return hashes

    def read_pending(self, node_id: str) -> dict | None:
        path = self.pending / f"{node_id}.json"
        require(not path.is_symlink(), "Unsafe pending marker.")
        if not path.exists():
            return None
        marker = _read_json(path)
        require(isinstance(marker, dict) and isinstance(marker.get("key"), str)
                and marker.get("node") == node_id, "Invalid pending marker; inspect cache and server.")
        return marker

    def mark_pending(self, key: str, node_id: str, client_id: str, prompt_id: str | None = None) -> None:
        atomic_json(self.pending / f"{node_id}.json", {"node": node_id, "key": key, "client_id": client_id, "prompt_id": prompt_id})

    def clear_pending(self, node_id: str, *, key: str | None = None) -> None:
        marker = self.read_pending(node_id)
        if marker is not None and (key is None or marker["key"] == key):
            (self.pending / f"{node_id}.json").unlink()

    def load_report(self) -> dict:
        report = _read_json(self.report)
        require(isinstance(report, dict) and report.get("schema") == 1
                and isinstance(report.get("nodes"), list)
                and isinstance(report.get("status"), str)
                and isinstance(report.get("elapsed_seconds"), (int, float)),
                "Invalid last-run report.")
        return report
