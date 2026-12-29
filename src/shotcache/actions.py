"""Explicit media adapters and an opt-in local command/ComfyUI interface."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from collections.abc import Callable
from pathlib import Path

from .model import TOKEN, Node, ShotCacheError, read_utf8, require, strict_json
from .remote_tts import synthesize
from .storage import digest, digest_file, safe_file
from .workflows import bind_workflow, load_workflow

MAX_JSON = 16 * 1024 * 1024
MAX_ARTIFACT = 1024 * 1024 * 1024


def executable(node: Node) -> Path | None:
    kind = node.action["type"]
    if kind.startswith("ffmpeg."):
        tool = "ffmpeg"
    elif kind == "blender.frame":
        tool = "blender"
    elif kind == "piper.tts":
        tool = "piper"
    elif kind == "adapter":
        tool = node.action["executable"]
    elif kind == "command":
        tool = node.action["argv"][0]
    else:
        tool = None
    if tool is None:
        return None
    # Relative executable paths are ambiguous in the staging working directory.
    if "/" in tool or "\\" in tool:
        require(Path(tool).is_absolute(), f"{node.id}: use an executable on PATH or an absolute path.")
    resolved = shutil.which(tool)
    if resolved is None:
        raise ShotCacheError(f"{node.id}: executable not found: {Path(tool).name}")
    path = Path(resolved).resolve()
    require(path.suffix.lower() not in {".cmd", ".bat"}, f"{node.id}: batch files are not supported.")
    return path


def tool_identity(node: Node) -> str | None:
    path = executable(node)
    if path is None:
        return None
    if node.action["type"] == "ffmpeg.concat":
        # Cache keys depend on both executables: compatibility decisions can
        # change when the probing tool changes.
        return digest({"ffmpeg": digest_file(path), "ffprobe": digest_file(probe_executable(node))})
    return digest_file(path)


def probe_executable(node: Node) -> Path:
    resolved = shutil.which("ffprobe")
    if resolved is None:
        raise ShotCacheError(f"{node.id}: executable not found: ffprobe")
    path = Path(resolved).resolve()
    require(path.suffix.lower() not in {".cmd", ".bat"}, "ffprobe must be an executable.")
    return path


def _clip_geometry(node: Node, path: Path) -> tuple:
    try:
        result = subprocess.run([str(probe_executable(node)), "-v", "error", "-protocol_whitelist", "file",
                                 "-f", "mov", "-select_streams", "v:0", "-show_entries",
                                 "stream=width,height,sample_aspect_ratio,r_frame_rate,avg_frame_rate",
                                 "-of", "json", str(path)], stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=30, check=False)
        require(result.returncode == 0, f"{node.id}: could not inspect an MP4 input.")
        data = strict_json(result.stdout.decode("utf-8"))
        stream = data["streams"][0]
        dimensions = (stream["width"], stream["height"], stream.get("sample_aspect_ratio", "1:1"))
        rates = (stream["r_frame_rate"], stream["avg_frame_rate"])
        require(all(type(n) is int and n > 0 for n in dimensions[:2]),
                f"{node.id}: invalid video dimensions.")
        require(rates[0] == rates[1] and rates[0] != "0/0",
                f"{node.id}: variable or unknown frame rate; normalize the clip first.")
        return dimensions + (rates[0],)
    except (subprocess.TimeoutExpired, OSError, UnicodeError, KeyError, IndexError, TypeError) as exc:
        raise ShotCacheError(f"{node.id}: could not inspect an MP4 video stream.") from exc


def _letterbox(action: dict) -> str:
    w, h = action["width"], action["height"]
    # Fit using display aspect ratio, not merely the stored pixel dimensions:
    # anamorphic video must not be squeezed when converted to square pixels.
    fit_w = f"max(2,trunc(min({w},{h}*dar)/2)*2)"
    fit_h = f"max(2,trunc(min({h},{w}/dar)/2)*2)"
    return (f"scale=w='{fit_w}':h='{fit_h}',setsar=1,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={action['fps']}")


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
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise ShotCacheError("ComfyUI request failed; submission may have occurred.") from exc


def _check_length(response, size: int) -> None:
    # A bounded read can return an incomplete body without raising IncompleteRead.
    # Chunked responses are checked by http.client itself.
    length = response.headers.get("Content-Length")
    if length is not None and not response.headers.get("Transfer-Encoding"):
        require(length.isascii() and length.isdecimal() and len(length) <= 20,
                "ComfyUI returned an invalid Content-Length.")
        require(size == int(length), "ComfyUI response was incomplete.")


def _json(opener, url: str, *, data: bytes | None = None, timeout: float = 30):
    try:
        with _open(opener, url, data=data, timeout=timeout) as response:
            payload = response.read(MAX_JSON + 1)
            _check_length(response, len(payload))
    except (OSError, http.client.HTTPException) as exc:
        raise ShotCacheError("ComfyUI response interrupted; check the server before retrying.") from exc
    require(len(payload) <= MAX_JSON, "ComfyUI response exceeds JSON limit.")
    try:
        return strict_json(payload.decode("utf-8"))
    except UnicodeError as exc:
        raise ShotCacheError("ComfyUI did not return UTF-8 JSON.") from exc


def comfy_run(action: dict, input_path: Path, output: Path,
              mark_submission: Callable[[str, str | None], None], *,
              resume_prompt_id: str | None = None,
              binding_inputs: dict[str, Path] | None = None) -> None:
    workflow = load_workflow(input_path)
    require(action["output_node"] in workflow, "ComfyUI output node is not present in workflow.")
    workflow = bind_workflow(workflow, action.get("bindings", []), binding_inputs or {})
    base = action["endpoint"].rstrip("/")
    # Numeric loopback origin only, no proxies, no redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    client_id = str(uuid.uuid4())
    deadline = time.monotonic() + action.get("timeout", 600)

    def remaining() -> float:
        value = deadline - time.monotonic()
        require(value > 0, "ComfyUI job timed out; check the server queue/history before retrying.")
        return min(30, value)

    if resume_prompt_id is None:
        mark_submission(client_id, None)
        reply = _json(opener, base + "/prompt", data=json.dumps({"prompt": workflow, "client_id": client_id}).encode(),
                      timeout=remaining())
        require(isinstance(reply, dict) and isinstance(reply.get("prompt_id"), str) and
                bool(reply["prompt_id"]), "ComfyUI did not acknowledge a prompt id.")
        prompt_id = reply["prompt_id"]
        mark_submission(client_id, prompt_id)
    else:
        # Resume is collection-only. Never POST a replacement prompt, including
        # when the server has lost the job or collection fails again.
        prompt_id = resume_prompt_id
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
            try:
                with _open(opener, base + "/view?" + query, timeout=remaining()) as response, output.open("wb") as target:
                    size = 0
                    while chunk := response.read(1024 * 1024):
                        remaining()
                        size += len(chunk)
                        require(size <= MAX_ARTIFACT, "ComfyUI output exceeds 1 GiB limit.")
                        target.write(chunk)
                    _check_length(response, size)
            except http.client.HTTPException as exc:
                raise ShotCacheError("ComfyUI artifact download interrupted; resume the acknowledged job.") from exc
            require(size > 0, "ComfyUI returned an empty output.")
            return
        time.sleep(min(.25, remaining()))



def _verify_pcm_wave(path: Path) -> None:
    require(0 < path.stat().st_size <= MAX_ARTIFACT, "Piper output is empty or exceeds 1 GiB.")
    try:
        with wave.open(str(path), "rb") as stream:
            frames = stream.getnframes()
            stride = stream.getnchannels() * stream.getsampwidth()
            require(frames > 0 and stride > 0 and stream.getframerate() > 0,
                    "Piper did not produce playable PCM WAV audio.")
            remaining = frames * stride
            while remaining > 0:
                data = stream.readframes(min(65536, (remaining + stride - 1) // stride))
                require(0 < len(data) <= remaining and len(data) % stride == 0, "Piper produced truncated WAV audio.")
                remaining -= len(data)
    except (wave.Error, EOFError) as exc:
        raise ShotCacheError("Piper did not produce valid PCM WAV audio.") from exc


def execute(node: Node, *, stage: Path, inputs: dict[str, Path], deps: dict[str, Path],
            outputs: dict[str, Path], allow_commands: bool, allow_comfyui: bool,
            mark_submission: Callable[[str, str | None], None],
            resume_prompt_id: str | None = None, allow_remote_tts: bool = False,
            allow_adapters: bool = False) -> None:
    action = node.action
    kind = action["type"]
    if kind == "adapter":
        require(allow_adapters, "External adapter execution requires --allow-adapters.")
        from .adapters import invoke
        invoke(node, executable(node), stage, inputs, deps, outputs)
    elif kind == "command":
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
    elif kind == "tts.remote":
        require(allow_remote_tts, "Remote TTS requires --allow-remote-tts (may incur provider charges).")
        output = next(iter(outputs.values()))
        synthesize(action, inputs[action["text"]], output, mark_submission)
        _verify_pcm_wave(safe_file(stage / "artifacts", output.name))
    elif kind == "piper.tts":
        require(allow_commands, "Piper voice models require --allow-commands (trusted local models only).")
        # Explicit local files only; no voice-name lookup or model fetching.
        text = inputs[action["text"]]
        require(bool(read_utf8(text, 1024 * 1024, "Narration text").strip()), "Narration text is empty.")
        model = inputs[action["model"]]
        config = inputs[action["config"]]
        config_data = strict_json(read_utf8(config, MAX_JSON, "Piper configuration"))
        require(isinstance(config_data, dict) and config_data.get("phoneme_type") == "espeak",
                "Piper integration supports local eSpeak voices; additional phonemizer models are not supported.")
        output = next(iter(outputs.values()))
        argv = [str(executable(node)), "--model", str(model), "--config", str(config),
                "--input-file", str(text), "--output-file", str(output)]
        if "speaker" in action:
            argv += ["--speaker", str(action["speaker"])]
        if "length_scale" in action:
            argv += ["--length-scale", str(action["length_scale"])]
        local_process(argv, cwd=stage / "work", timeout=action.get("timeout", 3600))
        _verify_pcm_wave(safe_file(stage / "artifacts", output.name))
    elif kind == "blender.frame":
        require(allow_commands, "Blender scenes require --allow-commands (trusted scene files only).")
        work = stage / "work"
        # Render a single declared frame to a staging file. Per-frame nodes can
        # be cached independently, and require no scripts in the blend file.
        argv = [str(executable(node)), "--background", "--factory-startup", "--disable-autoexec",
                str(inputs[action["scene"]]), "--threads", str(action.get("threads", 1)),
                "--render-output", str(work / "frame_####"), "--render-format", "PNG",
                "--use-extension", "1", "--render-frame", str(action["frame"])]
        local_process(argv, cwd=work, timeout=action.get("timeout", 3600))
        rendered = safe_file(work, f"frame_{action['frame']:04d}.png")
        with rendered.open("rb") as stream:
            require(stream.read(8) == b"\x89PNG\r\n\x1a\n", "Blender did not produce a PNG frame.")
        os.replace(rendered, next(iter(outputs.values())))
    elif kind == "comfyui":
        require(allow_comfyui, "ComfyUI execution requires --allow-comfyui (trusted server/workflows only).")
        comfy_run(action, inputs[action["workflow"]], next(iter(outputs.values())), mark_submission,
                  resume_prompt_id=resume_prompt_id, binding_inputs=inputs)
    elif kind == "ffmpeg.concat-audio":
        argv = [str(executable(node)), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        filters = []
        for i, ref in enumerate(action["clips"]):
            argv += ["-protocol_whitelist", "file", "-f", "wav", "-i", str(deps[ref])]
            filters.append(f"[{i}:a:0]aresample={action['sample_rate']},"
                           f"aformat=sample_fmts=s16:channel_layouts=mono[a{i}]")
        streams = "".join(f"[a{i}]" for i in range(len(filters)))
        filters.append(f"{streams}concat=n={len(filters)}:v=0:a=1[out]")
        argv += ["-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "pcm_s16le",
                 "-f", "wav", str(next(iter(outputs.values())))]
        local_process(argv, cwd=stage / "work", timeout=3600)
    elif kind == "ffmpeg.narrate":
        video = action["video"]
        audio = action["audio"]
        video_path = inputs[video["input"]] if "input" in video else deps[video["dependency"]]
        audio_path = inputs[audio["input"]] if "input" in audio else deps[audio["dependency"]]
        argv = [str(executable(node)), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-protocol_whitelist", "file", "-f", "mov", "-i", str(video_path),
                "-protocol_whitelist", "file", "-f", "wav", "-i", str(audio_path),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                "-af", "apad", "-shortest", "-movflags", "+faststart",
                "-f", "mp4", str(next(iter(outputs.values())))]
        local_process(argv, cwd=stage / "work", timeout=3600)
    else:
        # Structured adapters only: no user-provided FFmpeg flags or URL inputs.
        argv = [str(executable(node)), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        output = str(next(iter(outputs.values())))
        if kind == "ffmpeg.color":
            argv += ["-f", "lavfi", "-i", (f"color=c=0x{action['color'][1:]}:"
                     f"s={action['width']}x{action['height']}:r={action['fps']}:d={action['seconds']}"),
                     "-map", "0:v"]
        elif kind in {"ffmpeg.still", "ffmpeg.normalize"}:
            source = action["source"]
            path = inputs[source["input"]] if "input" in source else deps[source["dependency"]]
            if kind == "ffmpeg.still":
                decoder = "png" if path.suffix.lower() == ".png" else "mjpeg"
                argv += ["-protocol_whitelist", "file", "-f", "image2", "-pattern_type", "none",
                         "-framerate", str(action["fps"]), "-loop", "1", "-c:v", decoder, "-i", str(path),
                         "-t", str(action["seconds"])]
            else:
                argv += ["-protocol_whitelist", "file", "-f", "mov", "-i", str(path)]
            argv += ["-map", "0:v:0", "-vf", _letterbox(action)]
        else:
            geometry = None
            for ref in action["clips"]:
                props = _clip_geometry(node, deps[ref])
                if geometry is None:
                    geometry = props
                require(props == geometry,
                        f"{node.id}: incompatible clip geometry or frame rate at {ref}; normalize the clips first.")
                argv += ["-protocol_whitelist", "file", "-f", "mov", "-i", str(deps[ref])]
            count = len(action["clips"])
            stream_names = "".join(f"[{i}:v:0]" for i in range(count))
            argv += ["-filter_complex", f"{stream_names}concat=n={count}:v=1:a=0[v]", "-map", "[v]"]
        argv += ["-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "1", "-movflags", "+faststart",
                 "-f", "mp4", output]
        local_process(argv, cwd=stage / "work", timeout=3600)
