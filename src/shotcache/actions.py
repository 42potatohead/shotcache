"""Explicit media adapters and an opt-in local command/ComfyUI interface."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

from .model import Node, ShotCacheError, TOKEN, require, strict_json
from .storage import digest_file

MAX_JSON = 16 * 1024 * 1024
MAX_ARTIFACT = 1024 * 1024 * 1024


def executable(node: Node) -> Path | None:
    kind = node.action["type"]
    tool = "ffmpeg" if kind.startswith("ffmpeg.") else node.action["argv"][0] if kind == "command" else None
    if tool is None:
        return None
    # Relative executable paths are ambiguous in the staging working directory.
    if "/" in tool or "\\" in tool:
        require(Path(tool).is_absolute(), f"{node.id}: use an executable on PATH or an absolute path.")
    resolved = shutil.which(tool)
    require(resolved is not None, f"{node.id}: executable not found: {Path(tool).name}")
    path = Path(resolved).resolve()
    require(path.suffix.lower() not in {".cmd", ".bat"}, f"{node.id}: batch files are not supported.")
    return path


def tool_identity(node: Node) -> str | None:
    path = executable(node)
    return digest_file(path) if path else None


def local_process(argv: list[str], *, cwd: Path, timeout: float) -> None:
    try:
        # No shell, no inherited API credentials, no persisted subprocess logs.
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "PATHEXT", "LANG", "LC_ALL",
                                          "HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR")
               if k in os.environ}
        completed = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
                                   check=False)
        require(completed.returncode == 0, f"Action exited with status {completed.returncode}.")
    except subprocess.TimeoutExpired as exc:
        raise ShotCacheError("Action timed out.") from exc
    except OSError as exc:
        raise ShotCacheError(f"Could not start action: {exc.strerror}.") from exc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ShotCacheError("ComfyUI redirected the request; refusing to follow it.")


def _open(opener, url: str, *, data: bytes | None = None, timeout: float = 30):
    request = urllib.request.Request(url, data=data,
                                    headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        return opener.open(request, timeout=timeout)
    except (urllib.error.URLError, OSError) as exc:
        raise ShotCacheError("ComfyUI request failed; submission may have occurred.") from exc


def _json(opener, url: str, *, data: bytes | None = None, timeout: float = 30):
    with _open(opener, url, data=data, timeout=timeout) as response:
        payload = response.read(MAX_JSON + 1)
    require(len(payload) <= MAX_JSON, "ComfyUI response exceeds JSON limit.")
    try:
        return strict_json(payload.decode("utf-8"))
    except UnicodeError as exc:
        raise ShotCacheError("ComfyUI did not return UTF-8 JSON.") from exc


def comfy_run(action: dict, input_path: Path, output: Path, mark_submission: Callable[[str, str | None], None]) -> None:
    try:
        workflow = strict_json(input_path.read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise ShotCacheError("Workflow is not UTF-8 JSON.") from exc
    require(isinstance(workflow, dict) and bool(workflow) and all(
        isinstance(n, dict) and isinstance(n.get("class_type"), str) and isinstance(n.get("inputs"), dict)
        for n in workflow.values()), "ComfyUI requires an API-format workflow (not an editor export).")
    require(action["output_node"] in workflow, "ComfyUI output node is not present in workflow.")
    base = action["endpoint"].rstrip("/")
    # Numeric loopback origin only, no proxies, no redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    client_id = str(uuid.uuid4())
    deadline = time.monotonic() + action.get("timeout", 600)

    def remaining() -> float:
        value = deadline - time.monotonic()
        require(value > 0, "ComfyUI job timed out; check the server queue/history before retrying.")
        return min(30, value)

    mark_submission(client_id, None)
    reply = _json(opener, base + "/prompt", data=json.dumps({"prompt": workflow, "client_id": client_id}).encode(),
                  timeout=remaining())
    require(isinstance(reply, dict) and isinstance(reply.get("prompt_id"), str) and
            bool(reply["prompt_id"]), "ComfyUI did not acknowledge a prompt id.")
    prompt_id = reply["prompt_id"]
    mark_submission(client_id, prompt_id)
    while True:
        history = _json(opener, base + "/history/" + urllib.parse.quote(prompt_id, safe=""), timeout=remaining())
        require(isinstance(history, dict), "Unexpected history response.")
        result = history.get(prompt_id)
        if result:
            require(isinstance(result, dict), "Unexpected prompt history.")
            status = result.get("status", {})
            require(isinstance(status, dict) and status.get("completed") is True
                    and status.get("status_str") == "success",
                    "ComfyUI job did not complete successfully; inspect the server.")
            outputs = result.get("outputs", {})
            require(isinstance(outputs, dict), "Unexpected ComfyUI outputs.")
            node = outputs.get(action["output_node"], {})
            require(isinstance(node, dict), "Unexpected ComfyUI output node.")
            files = [item for group in ("images", "gifs", "videos", "audio")
                     for item in (node.get(group) if isinstance(node.get(group), list) else [])]
            require(len(files) == 1 and isinstance(files[0], dict),
                    "ComfyUI adapter requires exactly one file from the selected output node.")
            item = files[0]
            require(isinstance(item.get("filename"), str) and bool(item["filename"])
                    and isinstance(item.get("subfolder", ""), str) and item.get("type") == "output",
                    "ComfyUI output must identify a saved file.")
            require(Path(item["filename"]).suffix.casefold() == output.suffix.casefold(),
                    "ComfyUI returned an unexpected file extension.")
            query = urllib.parse.urlencode({"filename": item["filename"], "subfolder": item.get("subfolder", ""),
                                            "type": "output"})
            with _open(opener, base + "/view?" + query, timeout=remaining()) as response, output.open("wb") as target:
                size = 0
                while chunk := response.read(1024 * 1024):
                    remaining()
                    size += len(chunk)
                    require(size <= MAX_ARTIFACT, "ComfyUI output exceeds 1 GiB limit.")
                    target.write(chunk)
            require(size > 0, "ComfyUI returned an empty output.")
            return
        time.sleep(min(.25, remaining()))


def execute(node: Node, *, stage: Path, inputs: dict[str, Path], deps: dict[str, Path],
            outputs: dict[str, Path], allow_commands: bool, allow_comfyui: bool,
            mark_submission: Callable[[str, str | None], None]) -> None:
    action = node.action
    kind = action["type"]
    if kind == "command":
        require(allow_commands, "Command execution requires --allow-commands (trusted manifests only).")
        argv = [str(executable(node))]
        for token in action["argv"][1:]:
            match = TOKEN.fullmatch(token)
            if match:
                key, ref = match.groups()
                argv.append(str({"input": inputs, "dep": deps, "output": outputs}[key][ref]))
            else:
                argv.append(token)
        local_process(argv, cwd=stage / "work", timeout=action.get("timeout", 3600))
    elif kind == "comfyui":
        require(allow_comfyui, "ComfyUI execution requires --allow-comfyui (trusted server/workflows only).")
        comfy_run(action, inputs[action["workflow"]], next(iter(outputs.values())), mark_submission)
    else:
        # Structured adapters only: no user-provided FFmpeg flags or URL inputs.
        argv = [str(executable(node)), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        output = str(next(iter(outputs.values())))
        if kind == "ffmpeg.color":
            argv += ["-f", "lavfi", "-i", f"color=c=0x{action['color'][1:]}:"
                     f"s={action['width']}x{action['height']}:r={action['fps']}:d={action['seconds']}",
                     "-map", "0:v"]
        else:
            for ref in action["clips"]:
                argv += ["-protocol_whitelist", "file", "-f", "mov", "-i", str(deps[ref])]
            count = len(action["clips"])
            stream_names = "".join(f"[{i}:v:0]" for i in range(count))
            argv += ["-filter_complex", f"{stream_names}concat=n={count}:v=1:a=0[v]", "-map", "[v]"]
        argv += ["-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "1", "-movflags", "+faststart",
                 "-f", "mp4", output]
        local_process(argv, cwd=stage / "work", timeout=3600)
