"""Read and parameterize trusted ComfyUI API exports without changing their wiring."""
from __future__ import annotations

from pathlib import Path

from .model import ShotCacheError, read_utf8, require, strict_json

MAX_WORKFLOW = 16 * 1024 * 1024
MAX_TEXT = 1024 * 1024
SCALAR_TYPES = (str, int, float, bool)


def load_workflow(path: Path) -> dict:
    workflow = strict_json(read_utf8(path, MAX_WORKFLOW, "Workflow"))
    require(isinstance(workflow, dict) and bool(workflow) and all(
        isinstance(n, dict) and isinstance(n.get("class_type"), str)
        and isinstance(n.get("inputs"), dict) for n in workflow.values()),
        "ComfyUI requires an API-format workflow (not an editor export).")
    return workflow


def inspect_workflow(path: Path) -> list[dict]:
    """List node IDs and literal inputs without exposing prompt or credential values."""
    workflow = load_workflow(path)
    return [
        {"node": node_id, "class_type": node["class_type"],
         "inputs": {key: type(value).__name__ for key, value in node["inputs"].items()
                    if type(value) in SCALAR_TYPES}}
        for node_id, node in workflow.items()
    ]


def bind_workflow(workflow: dict, bindings: list[dict], inputs: dict[str, Path]) -> dict:
    """Apply validated bindings to a fresh workflow loaded from an immutable snapshot."""
    for binding in bindings:
        node_id, input_name = binding["node"], binding["input"]
        node = workflow.get(node_id)
        if node is None or input_name not in node["inputs"]:
            raise ShotCacheError(f"Binding target {node_id}:{input_name} does not exist in the API workflow.")
        old = node["inputs"][input_name]
        require(type(old) in SCALAR_TYPES,
                f"Binding {node_id}:{input_name} must target a literal scalar, not a connection.")
        value = (binding["value"] if "value" in binding
                 else read_utf8(inputs[binding["text_input"]], MAX_TEXT, "Bound text input"))
        require(type(value) is type(old) or (type(old) is float and type(value) is int),
                f"Binding {node_id}:{input_name} has incompatible type; expected {type(old).__name__}.")
        node["inputs"][input_name] = value
    return workflow
