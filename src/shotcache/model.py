"""Strict manifest parsing and DAG validation, with no execution."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from urllib.parse import urlsplit

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
TOKEN = re.compile(r"\{(input|dep|output):([^{}]+)\}\Z")
COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")
CACHE_DIR = ".shotcache"


class ShotCacheError(Exception):
    """Expected user-facing error."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ShotCacheError(message)


def name(value: Any, label: str) -> str:
    require(isinstance(value, str) and NAME.fullmatch(value) is not None
            and not PureWindowsPath(value).is_reserved(),
            f"Invalid {label}: use letters, digits, hyphens or underscores.")
    return value


def relative(value: Any, label: str) -> str:
    require(isinstance(value, str) and bool(value), f"Invalid {label}.")
    path = PurePosixPath(value)
    win = PureWindowsPath(value)
    parts = value.split("/")
    require(not path.is_absolute() and not win.drive and not win.root
            and "\\" not in value and not any(p in ("", ".", "..") for p in parts)
            and not any(ord(c) < 32 or c in '<>:"|?*' for c in value)
            and not any(p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved() for p in parts),
            f"{label} must be a safe project-relative path.")
    return value


def object_fields(value: Any, required: set[str], optional: set[str], label: str) -> dict:
    require(isinstance(value, dict), f"{label} must be an object.")
    require(required <= value.keys(), f"{label} is missing: {', '.join(sorted(required - value.keys()))}.")
    require(value.keys() <= required | optional, f"{label} has unknown fields: {', '.join(sorted(value.keys() - required - optional))}.")
    return value


def positive_number(value: Any, lower: float, upper: float, label: str, *, integer=False) -> None:
    require(type(value) in ((int,) if integer else (int, float)) and lower <= value <= upper,
            f"{label} must be between {lower} and {upper}.")


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}.")
        result[key] = value
    return result


def strict_json(text: str) -> Any:
    def bad_constant(_: str) -> Any:
        raise ShotCacheError("JSON must not contain NaN or Infinity.")
    try:
        def finite_float(value: str) -> float:
            result = float(value)
            require(math.isfinite(result), "JSON must not contain non-finite numbers.")
            return result

        result = json.loads(text, object_pairs_hook=unique_pairs, parse_constant=bad_constant,
                            parse_float=finite_float)
        # JSON accepts escaped lone UTF-16 surrogates, which cannot be encoded
        # into the UTF-8 canonical representation used for cache keys.
        stack = [result]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                item.encode("utf-8")
            elif isinstance(item, dict):
                stack.extend(item.keys())
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
        return result
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ShotCacheError(f"Invalid JSON: {exc}") from exc


def read_utf8(path: Path, limit: int, label: str) -> str:
    """Read a bounded UTF-8 file without exposing its contents in errors."""
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, f"{label} exceeds its size limit.")
    try:
        return data.decode("utf-8")
    except UnicodeError as exc:
        raise ShotCacheError(f"{label} is not UTF-8.") from exc


@dataclass(frozen=True)
class Node:
    id: str
    needs: tuple[str, ...]
    inputs: dict[str, str]
    outputs: dict[str, str]
    action: dict
    resources: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Project:
    root: Path
    manifest: Path
    nodes: dict[str, Node]
    order: tuple[str, ...]


def _ref_parts(value: Any, node: Node) -> tuple[str, ...]:
    require(isinstance(value, str), f"{node.id}: dependency reference must be a string.")
    parts = value.split(":")
    require(len(parts) == 2 and parts[0] in node.needs,
            f"{node.id}: reference {value!r} must be node:output, with node declared in needs.")
    name(parts[1], "dependency output")
    return tuple(parts)


def _media_source(source: Any, node: Node) -> str | None:
    """Return the dependency reference, or validate a declared input label."""
    require(isinstance(source, dict) and len(source) == 1,
            f"{node.id}: source must specify exactly one input or dependency.")
    if "input" in source:
        require(isinstance(source["input"], str) and source["input"] in node.inputs,
                f"{node.id}: source must name a declared input.")
        return None
    require("dependency" in source, f"{node.id}: source must specify input or dependency.")
    _ref_parts(source["dependency"], node)
    return source["dependency"]


def _media_dimensions(action: dict, label: str) -> None:
    for dim in ("width", "height"):
        positive_number(action[dim], 2, 4096, dim, integer=True)
        require(action[dim] % 2 == 0, f"{label}: {dim} must be even.")
    positive_number(action["fps"], 1, 120, "fps", integer=True)


def _media_duration(action: dict, label: str) -> None:
    positive_number(action["seconds"], .01, 120, "seconds")
    require(action["seconds"] * action["fps"] >= 1, f"{label}: duration must span at least one frame.")


def _video_output(node: Node, label: str) -> None:
    require(len(node.outputs) == 1 and next(iter(node.outputs.values())).lower().endswith(".mp4"),
            f"{label}: exactly one .mp4 output required.")


def _validate_action(node: Node) -> None:
    action = node.action
    require(isinstance(action, dict), f"{node.id}: action must be an object.")
    kind = action.get("type")
    require(isinstance(kind, str), f"{node.id}: action type must be a string.")
    label = f"{node.id} action"
    if kind == "ffmpeg.color":
        object_fields(action, {"type", "color", "width", "height", "fps", "seconds"}, set(), label)
        require(isinstance(action["color"], str) and COLOR.fullmatch(action["color"]) is not None,
                f"{label}: color must be #RRGGBB.")
        _media_dimensions(action, label)
        _media_duration(action, label)
        _video_output(node, label)
    elif kind in {"ffmpeg.still", "ffmpeg.normalize"}:
        fields = {"type", "source", "width", "height", "fps"}
        if kind == "ffmpeg.still":
            fields.add("seconds")
        object_fields(action, fields, set(), label)
        _media_source(action["source"], node)
        _media_dimensions(action, label)
        if kind == "ffmpeg.still":
            _media_duration(action, label)
        _video_output(node, label)
    elif kind == "ffmpeg.concat-audio":
        object_fields(action, {"type", "clips", "sample_rate"}, set(), label)
        require(isinstance(action["clips"], list) and 1 <= len(action["clips"]) <= 256,
                f"{label}: clips must contain 1–256 dependency output references.")
        for ref in action["clips"]:
            _ref_parts(ref, node)
        positive_number(action["sample_rate"], 8000, 48000, "sample_rate", integer=True)
        require(len(node.outputs) == 1 and next(iter(node.outputs.values())).lower().endswith(".wav"),
                f"{label}: exactly one .wav output required.")
    elif kind == "ffmpeg.narrate":
        object_fields(action, {"type", "video", "audio", "duration"}, set(), label)
        _media_source(action["video"], node)
        _media_source(action["audio"], node)
        require(action["duration"] == "video", f"{label}: duration must explicitly be video.")
        _video_output(node, label)
    elif kind == "ffmpeg.concat":
        object_fields(action, {"type", "clips"}, set(), label)
        require(isinstance(action["clips"], list) and 1 <= len(action["clips"]) <= 256,
                f"{label}: clips must contain 1–256 dependency output references.")
        for ref in action["clips"]:
            _ref_parts(ref, node)
        _video_output(node, label)
    elif kind == "tts.remote":
        object_fields(action, {"type", "provider", "text", "model", "voice", "runtime"},
                      {"style", "voice_settings", "seed", "timeout"}, label)
        require(action["provider"] in {"gemini", "elevenlabs"} if isinstance(action["provider"], str) else False,
                f"{label}: unsupported remote TTS provider.")
        require(isinstance(action["text"], str) and action["text"] in node.inputs
                and node.inputs[action["text"]].lower().endswith(".txt"),
                f"{label}: text must name a declared .txt input.")
        for field in ("model", "voice"):
            require(isinstance(action[field], str)
                    and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", action[field]) is not None,
                    f"{label}: invalid {field} identifier.")
        require(not action["voice"].startswith("voicekey_"),
                f"{label}: use a normal voice ID, not a secret voice key.")
        require(isinstance(action["runtime"], str) and bool(action["runtime"].strip()),
                f"{label}: runtime must pin the model/voice/account revision without credentials.")
        require(len(node.outputs) == 1 and next(iter(node.outputs.values())).lower().endswith(".wav"),
                f"{label}: exactly one .wav output required.")
        if action["provider"] == "gemini":
            require("seed" not in action and "voice_settings" not in action,
                    f"{label}: seed and voice_settings are ElevenLabs options.")
            if "style" in action:
                require(isinstance(action["style"], str) and 0 < len(action["style"]) <= 2048,
                        f"{label}: style must be 1–2048 characters.")
        else:
            require("style" not in action, f"{label}: style text is a Gemini option.")
            if "seed" in action:
                positive_number(action["seed"], 0, 4294967295, "seed", integer=True)
            if "voice_settings" in action:
                settings = object_fields(action["voice_settings"], set(),
                                         {"stability", "similarity_boost", "style", "use_speaker_boost", "speed"},
                                         "ElevenLabs voice_settings")
                for field in ("stability", "similarity_boost", "style"):
                    if field in settings:
                        positive_number(settings[field], 0, 1, field)
                if "speed" in settings:
                    positive_number(settings["speed"], 0.7, 1.2, "speed")
                if "use_speaker_boost" in settings:
                    require(type(settings["use_speaker_boost"]) is bool, f"{label}: use_speaker_boost must be boolean.")
        if "timeout" in action:
            positive_number(action["timeout"], 1, 600, "timeout")
    elif kind == "piper.tts":
        object_fields(action, {"type", "text", "model", "config", "runtime"},
                      {"speaker", "length_scale", "timeout"}, label)
        for field, suffix in (("text", ".txt"), ("model", ".onnx"), ("config", ".json")):
            require(isinstance(action[field], str) and action[field] in node.inputs
                    and node.inputs[action[field]].lower().endswith(suffix),
                    f"{label}: {field} must name a declared {suffix} input.")
        require(isinstance(action["runtime"], str) and bool(action["runtime"].strip()),
                f"{label}: runtime must pin the Piper and ONNX environment.")
        require(len(node.outputs) == 1 and next(iter(node.outputs.values())).lower().endswith(".wav"),
                f"{label}: exactly one .wav output required.")
        if "speaker" in action:
            positive_number(action["speaker"], 0, 100000, "speaker", integer=True)
        if "length_scale" in action:
            positive_number(action["length_scale"], 0.1, 10, "length_scale")
        if "timeout" in action:
            positive_number(action["timeout"], 1, 86400, "timeout")
    elif kind == "blender.frame":
        object_fields(action, {"type", "scene", "frame", "runtime"}, {"threads", "timeout"}, label)
        require(isinstance(action["scene"], str) and action["scene"] in node.inputs
                and node.inputs[action["scene"]].lower().endswith(".blend"),
                f"{label}: scene must name a declared .blend input.")
        positive_number(action["frame"], 1, 999999, "frame", integer=True)
        require(isinstance(action["runtime"], str) and bool(action["runtime"].strip()),
                f"{label}: runtime must pin Blender environment and packed assets.")
        require(len(node.outputs) == 1 and next(iter(node.outputs.values())).lower().endswith(".png"),
                f"{label}: exactly one .png output required.")
        if "threads" in action:
            positive_number(action["threads"], 1, 256, "threads", integer=True)
        if "timeout" in action:
            positive_number(action["timeout"], 1, 86400, "timeout")
    elif kind == "adapter":
        object_fields(action, {"type", "executable", "runtime", "config"}, {"script", "timeout"}, label)
        require(isinstance(action["executable"], str) and bool(action["executable"])
                and "\x00" not in action["executable"], f"{label}: invalid executable.")
        require(isinstance(action["runtime"], str) and bool(action["runtime"].strip()),
                f"{label}: runtime must pin adapter and external dependencies.")
        require(isinstance(action["config"], dict), f"{label}: config must be a JSON object.")
        if "script" in action:
            require(isinstance(action["script"], str) and action["script"] in node.inputs,
                    f"{label}: script must name a declared input.")
        if "timeout" in action:
            positive_number(action["timeout"], 1, 86400, "timeout")
    elif kind == "command":
        object_fields(action, {"type", "argv"}, {"timeout"}, label)
        argv = action["argv"]
        require(isinstance(argv, list) and bool(argv) and all(isinstance(arg, str) and "\x00" not in arg for arg in argv),
                f"{label}: argv must be a nonempty array of strings.")
        require(not TOKEN.fullmatch(argv[0]) and bool(argv[0]), f"{label}: argv[0] must name an executable.")
        # A local program can perform arbitrary actions. It is opt-in at run time.
        for arg in argv[1:]:
            match = TOKEN.fullmatch(arg)
            if not match:
                continue
            key, value = match.groups()
            if key == "dep":
                _ref_parts(value, node)
            else:
                require(value in (node.inputs if key == "input" else node.outputs),
                        f"{label}: unknown {key} reference {value!r}.")
        if "timeout" in action:
            positive_number(action["timeout"], 1, 86400, "timeout")
    elif kind == "comfyui":
        object_fields(action, {"type", "endpoint", "workflow", "output_node", "runtime"}, {"timeout", "bindings"}, label)
        require(isinstance(action["endpoint"], str), f"{label}: endpoint must be an HTTP loopback origin.")
        try:
            endpoint = urlsplit(action["endpoint"])
            port = endpoint.port
        except ValueError as exc:
            raise ShotCacheError(f"{label}: invalid endpoint.") from exc
        require(endpoint.scheme == "http" and endpoint.hostname in {"127.0.0.1", "::1"}
                and port is not None and not endpoint.username and not endpoint.password
                and endpoint.path in ("", "/", "/api", "/api/") and not endpoint.query and not endpoint.fragment,
                f"{label}: endpoint must be http://127.0.0.1:PORT or http://[::1]:PORT, optionally ending in /api.")
        require(isinstance(action["workflow"], str) and action["workflow"] in node.inputs,
                f"{label}: workflow must name a declared input JSON file.")
        require(isinstance(action["output_node"], str) and bool(action["output_node"]),
                f"{label}: output_node must identify an API-format output node.")
        require(isinstance(action["runtime"], str) and bool(action["runtime"].strip()),
                f"{label}: runtime must pin the server/model environment; never use credentials.")
        require(len(node.outputs) == 1, f"{label}: exactly one output required.")
        bindings = action.get("bindings", [])
        require(isinstance(bindings, list) and len(bindings) <= 256,
                f"{label}: bindings must be a list of at most 256 entries.")
        seen_bindings = set()
        for binding in bindings:
            object_fields(binding, {"node", "input"}, {"value", "text_input"}, "ComfyUI binding")
            require(all(isinstance(binding[key], str) and bool(binding[key])
                        for key in ("node", "input")), f"{label}: binding node and input must be nonempty strings.")
            target = (binding["node"], binding["input"])
            require(target not in seen_bindings, f"{label}: duplicate binding target.")
            seen_bindings.add(target)
            require(("value" in binding) != ("text_input" in binding),
                    f"{label}: binding requires exactly one value or text_input.")
            if "value" in binding:
                require(type(binding["value"]) in (str, int, float, bool),
                        f"{label}: binding value must be a scalar string, number or boolean.")
            else:
                require(isinstance(binding["text_input"], str) and binding["text_input"] in node.inputs
                        and binding["text_input"] != action["workflow"],
                        f"{label}: text_input must name a declared input other than the workflow.")
        if "timeout" in action:
            positive_number(action["timeout"], 1, 86400, "timeout")
    else:
        raise ShotCacheError(f"{label}: unsupported type {kind!r}.")


def load_project(manifest: Path) -> Project:
    manifest = manifest.resolve()
    try:
        data = strict_json(manifest.read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise ShotCacheError("Manifest is not UTF-8 JSON.") from exc
    except OSError as exc:
        raise ShotCacheError(f"Cannot read manifest: {manifest.name}: {exc.strerror}") from exc
    object_fields(data, {"version", "nodes"}, set(), "manifest")
    require(type(data["version"]) is int and data["version"] == 1, "Unsupported manifest version.")
    require(isinstance(data["nodes"], dict) and bool(data["nodes"]), "nodes must be a nonempty object.")
    require(len(data["nodes"]) <= 10000, "Too many nodes (maximum 10,000).")
    nodes = {}
    require(len({key.casefold() for key in data["nodes"]}) == len(data["nodes"]), "Case-insensitive duplicate node names.")
    for node_id, spec in data["nodes"].items():
        name(node_id, "node name")
        object_fields(spec, {"action", "outputs"}, {"needs", "inputs", "resources"}, node_id)
        needs = spec.get("needs", [])
        require(isinstance(needs, list) and all(isinstance(n, str) for n in needs),
                f"{node_id}: needs must be an array of node names.")
        require(len(set(needs)) == len(needs), f"{node_id}: duplicate needs entries.")
        for n in needs:
            name(n, "dependency name")
        inputs = spec.get("inputs", {})
        outputs = spec["outputs"]
        require(isinstance(inputs, dict), f"{node_id}: inputs must be an object.")
        require(isinstance(outputs, dict) and bool(outputs), f"{node_id}: outputs must be a nonempty object.")
        require(len({key.casefold() for key in inputs}) == len(inputs), f"{node_id}: duplicate input names.")
        for key, value in inputs.items():
            name(key, "input name")
            relative(value, "input path")
            require(value.split("/")[0].casefold() != CACHE_DIR.casefold(),
                    f"{node_id}: use a dependency reference rather than a cache path.")
        for key, value in outputs.items():
            name(key, "output name")
            relative(value, "output filename")
            require("/" not in value, f"{node_id}: outputs must have simple filenames.")
        require(len({key.casefold() for key in outputs}) == len(outputs), f"{node_id}: duplicate output names.")
        require(len({v.casefold() for v in outputs.values()}) == len(outputs),
                f"{node_id}: duplicate output filenames.")
        resources = object_fields(spec.get("resources", {}), set(), {"cpu", "gpu_mib"}, f"{node_id} resources")
        if "cpu" in resources:
            positive_number(resources["cpu"], 1, 256, "cpu slots", integer=True)
        if "gpu_mib" in resources:
            positive_number(resources["gpu_mib"], 0, 1048576, "gpu_mib", integer=True)
        n = Node(node_id, tuple(sorted(needs)), inputs, outputs, spec["action"], resources)
        _validate_action(n)
        nodes[node_id] = n

    # Deterministic topological order (independent of JSON mapping order).
    import graphlib

    for node in nodes.values():
        for dep in node.needs:
            require(dep in nodes, f"{node.id}: missing dependency {dep}.")
        action = node.action
        refs = []
        if action["type"] in {"ffmpeg.concat", "ffmpeg.concat-audio"}:
            refs = action["clips"]
        elif action["type"] in {"ffmpeg.still", "ffmpeg.normalize"}:
            ref = _media_source(action["source"], node)
            if ref is not None:
                refs = [ref]
        elif action["type"] == "ffmpeg.narrate":
            refs = [ref for field in ("video", "audio")
                    if (ref := _media_source(action[field], node)) is not None]
        elif action["type"] == "command":
            refs = [m.group(2) for arg in action["argv"][1:]
                    if (m := TOKEN.fullmatch(arg)) and m.group(1) == "dep"]
        for ref in refs:
            dep, output = _ref_parts(ref, node)
            require(output in nodes[dep].outputs, f"{node.id}: {ref} refers to an unknown output.")
        if action["type"] in {"ffmpeg.still", "ffmpeg.normalize"}:
            source = action["source"]
            if "input" in source:
                filename = node.inputs[source["input"]]
            else:
                dep, output = _ref_parts(source["dependency"], node)
                filename = nodes[dep].outputs[output]
            suffixes = {".png", ".jpeg", ".jpg"} if action["type"] == "ffmpeg.still" else {".mp4"}
            require(PurePosixPath(filename).suffix.lower() in suffixes,
                    f"{node.id}: unsupported source format; expected {', '.join(sorted(suffixes))}.")
        elif action["type"] == "ffmpeg.narrate":
            for field, suffix in (("video", ".mp4"), ("audio", ".wav")):
                source = action[field]
                if "input" in source:
                    filename = node.inputs[source["input"]]
                else:
                    dep, output = _ref_parts(source["dependency"], node)
                    filename = nodes[dep].outputs[output]
                require(PurePosixPath(filename).suffix.lower() == suffix,
                        f"{node.id}: narration {field} must be a {suffix} file.")
        elif action["type"] == "ffmpeg.concat-audio":
            for ref in action["clips"]:
                dep, output = _ref_parts(ref, node)
                require(PurePosixPath(nodes[dep].outputs[output]).suffix.lower() == ".wav",
                        f"{node.id}: audio concat inputs must be .wav artifacts.")
        elif action["type"] == "ffmpeg.concat":
            for ref in action["clips"]:
                dep, output = _ref_parts(ref, node)
                require(PurePosixPath(nodes[dep].outputs[output]).suffix.lower() == ".mp4",
                        f"{node.id}: concat inputs must be .mp4 artifacts.")
    try:
        order = tuple(graphlib.TopologicalSorter(
            {node_id: nodes[node_id].needs for node_id in sorted(nodes)}
        ).static_order())
    except graphlib.CycleError as exc:
        raise ShotCacheError(f"Dependency cycle: {' -> '.join(exc.args[1])}") from exc
    return Project(manifest.parent, manifest, nodes, order)
