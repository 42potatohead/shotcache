"""Versioned out-of-process adapter contract. No automatic plugin discovery."""
from __future__ import annotations

import json
from pathlib import Path

from .model import Node, require


def invoke(node: Node, executable: Path | None, stage: Path, inputs: dict[str, Path],
           deps: dict[str, Path], outputs: dict[str, Path]) -> None:
    """Give an explicitly trusted program only staged artifact paths and config.

    The adapter writes every declared output and exits zero. Cache.commit
    independently verifies that the declared artifacts exist and are safe.
    The subprocess is not sandboxed and receives no inherited API key env vars.
    """
    from .actions import local_process

    require(executable is not None, "Adapter executable required.")
    action = node.action
    request = stage / "work" / "adapter-request.json"
    payload = {
        "protocol": 1,
        "config": action["config"],
        "inputs": {k: str(v) for k, v in inputs.items() if k != action.get("script")},
        "dependencies": {k: str(v) for k, v in deps.items()},
        "outputs": {k: str(v) for k, v in outputs.items()},
    }
    with request.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
    argv = [str(executable)]
    if "script" in action:
        argv.append(str(inputs[action["script"]]))
    argv.append(str(request))
    local_process(argv, cwd=stage / "work", timeout=action.get("timeout", 3600))
