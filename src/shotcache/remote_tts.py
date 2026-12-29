"""Explicit BYO-key speech adapters, with fixed HTTPS destinations and no retries."""
from __future__ import annotations

import base64
import binascii
import http.client
import json
import os
import time
import urllib.error
import urllib.request
import uuid
import wave
from collections.abc import Callable
from pathlib import Path

from .model import ShotCacheError, read_utf8, require, strict_json

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
ELEVENLABS_URL = "https://api.elevenlabs.io/v1/text-to-speech/"
KEY_ENV = {"gemini": "GEMINI_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
MAX_AUDIO = 64 * 1024 * 1024
MAX_JSON = (MAX_AUDIO * 4 // 3) + 1024 * 1024
MAX_TEXT = 64 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ShotCacheError("Remote TTS redirected the request; refusing to follow it.")


def _request(url: str, body: dict, headers: dict[str, str], timeout: float, limit: int) -> tuple[bytes, str]:
    """One POST, bounded body, no proxies or redirects, no response-body logging."""
    request = urllib.request.Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"}, method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    deadline = time.monotonic() + timeout
    try:
        with opener.open(request, timeout=timeout) as response:
            mime = response.headers.get_content_type()
            advertised = response.headers.get("Content-Length")
            if advertised is not None and not response.headers.get("Transfer-Encoding"):
                require(advertised.isascii() and advertised.isdecimal() and len(advertised) <= 20
                        and int(advertised) <= limit, "Remote TTS returned an invalid response length.")
            data = bytearray()
            while chunk := response.read(min(1024 * 1024, limit + 1 - len(data))):
                require(time.monotonic() <= deadline, "Remote TTS response timed out.")
                data.extend(chunk)
                require(len(data) <= limit, "Remote TTS response exceeds size limit.")
            if advertised is not None and not response.headers.get("Transfer-Encoding"):
                require(len(data) == int(advertised), "Remote TTS response was incomplete.")
            require(bool(data) and time.monotonic() <= deadline, "Remote TTS returned no complete audio response.")
            return bytes(data), mime
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        # A provider body can echo sensitive text. Never surface it.
        raise ShotCacheError(f"Remote TTS returned HTTP {code}; inspect the provider before retrying.") from None
    except (OSError, urllib.error.URLError, http.client.HTTPException, ValueError):
        raise ShotCacheError("Remote TTS request failed; billing may have occurred. Check the provider before retrying.") from None


def _gemini_audio(payload: bytes) -> bytes:
    # Parse provider data without exposing malformed JSON or transcript content.
    try:
        reply = strict_json(payload.decode("utf-8"))
        require(isinstance(reply, dict) and reply.get("status") == "completed",
                "Remote TTS interaction did not complete.")
        steps = reply.get("steps", [])
        require(isinstance(steps, list), "Remote TTS returned invalid steps.")
        audio = []
        for step in steps:
            if isinstance(step, dict) and step.get("type") == "model_output":
                content = step.get("content", [])
                require(isinstance(content, list), "Remote TTS returned invalid output.")
                audio.extend(part for part in content if isinstance(part, dict) and part.get("type") == "audio")
        require(len(audio) == 1, "Expected one complete Gemini audio result.")
        part = audio[0]
        require(part.get("mime_type", "audio/wav") in {"audio/wav", "audio/x-wav"}
                and isinstance(part.get("data"), str), "Gemini did not return WAV audio.")
        decoded = base64.b64decode(part["data"], validate=True)
        require(0 < len(decoded) <= MAX_AUDIO and decoded.startswith(b"RIFF")
                and decoded[8:12] == b"WAVE", "Gemini returned invalid WAV audio.")
        return decoded
    except (ShotCacheError, UnicodeError, ValueError, binascii.Error):
        raise ShotCacheError("Gemini returned an invalid or incomplete WAV result; inspect provider usage before retrying.") from None


def synthesize(action: dict, text_path: Path, output: Path,
               mark_submission: Callable[[str, str | None], None]) -> None:
    provider = action["provider"]
    env = KEY_ENV[provider]
    api_key = os.environ.get(env, "")
    require(bool(api_key) and api_key.isascii() and all(33 <= ord(ch) <= 126 for ch in api_key),
            f"Set {env} in your environment before generating speech.")
    text = read_utf8(text_path, MAX_TEXT, "Narration text")
    require(bool(text.strip()), "Narration text is empty.")
    timeout = action.get("timeout", 120)

    if provider == "gemini":
        content = {"type": "text", "text": text}
        if "style" in action:
            content["annotations"] = [{"type": "speech_metadata", "style": action["style"]}]
        body = {
            "model": action["model"],
            "input": [{"type": "user_input", "content": [content]}],
            "response_format": {"type": "audio", "mime_type": "audio/wav"},
            "generation_config": {"speech_config": [{"voice": action["voice"]}]},
        }
        mark_submission(str(uuid.uuid4()), None)
        data, mime = _request(GEMINI_URL, body, {"x-goog-api-key": api_key, "Accept": "application/json"},
                              timeout, MAX_JSON)
        require(mime == "application/json", "Gemini returned unexpected response type.")
        output.write_bytes(_gemini_audio(data))
    else:
        body = {"text": text, "model_id": action["model"]}
        for field in ("voice_settings", "seed"):
            if field in action:
                body[field] = action[field]
        url = ELEVENLABS_URL + action["voice"] + "?output_format=pcm_24000"
        mark_submission(str(uuid.uuid4()), None)
        data, mime = _request(url, body, {"xi-api-key": api_key, "Accept": "application/octet-stream"},
                              timeout, MAX_AUDIO)
        require(mime in {"application/octet-stream", "audio/pcm", "audio/x-pcm", "audio/l16", "audio/raw"},
                "ElevenLabs returned unexpected PCM response type.")
        require(len(data) > 0 and len(data) % 2 == 0,
                "ElevenLabs returned empty or incomplete 16-bit PCM audio.")
        with wave.open(str(output), "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(24000)
            stream.writeframes(data)
