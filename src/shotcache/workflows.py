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


def import_workflow(path: Path, destination: Path, *, runtime: str,
                    endpoint: str = "http://127.0.0.1:8188", output_node: str | None = None,
                    output: str = "image.png", shots: int = 1,
                    text_fields: list[str] | None = None, seed_field: str | None = None) -> Path:
    """Scaffold a new local project from a trusted API export without executing it.

    A shot is the whole graph, not an inferred subgraph. Only explicitly
    selected literals are made editable; ambiguous outputs require selection.
    """
    import json
    from .model import Node, _validate_action, positive_number, relative
    from .storage import unsafe_link

    positive_number(shots, 1, 256, "shots", integer=True)
    relative(output, "output filename")
    require("/" not in output, "Output must be a simple filename.")
    workflow = load_workflow(path)
    if output_node is None:
        candidates = [key for key, node in workflow.items() if node["class_type"] == "SaveImage"]
        require(len(candidates) == 1, "Select the saved output node explicitly with --output-node.")
        output_node = candidates[0]
    require(output_node in workflow, "Output node does not exist in the workflow.")

    def field(spec, expected):
        node_id, sep, field_id = spec.partition(":")
        require(bool(sep) and node_id in workflow and field_id in workflow[node_id]["inputs"],
                "Binding must be an existing NODE:INPUT.")
        value = workflow[node_id]["inputs"][field_id]
        require(type(value) is expected, f"Selected field must be {expected.__name__}.")
        return node_id, field_id, value

    texts = [field(s, str) for s in (text_fields or [])]
    require(len(texts) <= 64 and len({(n, f) for n, f, _ in texts}) == len(texts),
            "Choose at most 64 distinct text fields.")
    for _, _, value in texts:
        require(len(value.encode("utf-8")) <= MAX_TEXT, "Selected text field exceeds the binding limit.")
    seed = field(seed_field, int) if seed_field else None
    if seed:
        require(0 <= seed[2] <= 2**64 - shots, "Seed sequence exceeds the nonnegative 64-bit range.")
    nodes = {}
    files = {}
    for index in range(1, shots + 1):
        shot = f"shot{index:03}"
        inputs = {"workflow": "workflow.json"}
        bindings = []
        for number, (node_id, field_id, value) in enumerate(texts, 1):
            label = f"text{number:02}"
            filename = f"{shot}-{label}.txt"
            inputs[label] = filename
            files[filename] = value
            bindings.append({"node": node_id, "input": field_id, "text_input": label})
        if seed:
            bindings.append({"node": seed[0], "input": seed[1], "value": seed[2] + index - 1})
        action = {"type": "comfyui", "endpoint": endpoint, "runtime": runtime,
                  "workflow": "workflow", "output_node": output_node}
        if bindings:
            action["bindings"] = bindings
        spec = {"inputs": inputs, "outputs": {"artifact": output}, "action": action}
        _validate_action(Node(shot, (), inputs, spec["outputs"], action))
        nodes[shot] = spec
    try:
        parent = destination.parent.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ShotCacheError("Import destination parent must exist.") from exc
    require(parent.is_dir() and destination.name not in {"", ".", ".."}, "Invalid destination.")
    root = parent / destination.name
    require(not root.exists() and not unsafe_link(root), "Import destination already exists.")
    # All semantic validation precedes exclusive directory creation. Never overwrite.
    root.mkdir()
    files["workflow.json"] = json.dumps(workflow, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    files["shotcache.json"] = json.dumps({"version": 1, "nodes": nodes}, indent=2,
                                        ensure_ascii=False, allow_nan=False) + "\n"
    for filename, content in files.items():
        with (root / filename).open("x", encoding="utf-8", newline="") as stream:
            stream.write(content)
    return root / "shotcache.json"
