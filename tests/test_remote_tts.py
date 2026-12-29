from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import unittest
import urllib.error
import wave
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from shotcache.engine import plan, run
from shotcache.model import ShotCacheError, load_project
from shotcache.remote_tts import ELEVENLABS_URL, GEMINI_URL, NoRedirect
from shotcache.reporting import pending_jobs


def wav_bytes():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(24000)
        stream.writeframes(b"\x01\x00" * 32)
    return buf.getvalue()


class Response(io.BytesIO):
    def __init__(self, data, mime, length=None):
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Type"] = mime
        self.headers["Content-Length"] = str(len(data) if length is None else length)


class RemoteTtsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "speech.txt").write_text("First line", encoding="utf-8")
        (self.root / "other.txt").write_text("Second line", encoding="utf-8")
        node = {"inputs": {"words": "speech.txt"}, "outputs": {"wav": "voice.wav"},
                "action": {"type": "tts.remote", "provider": "gemini", "text": "words", "model": "gemini-3.8-flash-tts",
                           "voice": "Kore", "style": "cheerful", "runtime": "voice-revision-1", "timeout": 4}}
        self.spec = {"version": 1, "nodes": {"voice": node}}
        self.requests = []
        self.mode = "success"
        self.keypatch = patch.dict(os.environ, {"GEMINI_API_KEY": "TEST-GEMINI-KEY",
                                               "ELEVENLABS_API_KEY": "TEST-ELEVEN-KEY"})
        self.keypatch.start()
        self.addCleanup(self.keypatch.stop)
        self.opener = patch("shotcache.remote_tts.urllib.request.build_opener")
        self.mock = self.opener.start()
        self.mock.return_value.open.side_effect = self.respond
        self.addCleanup(self.opener.stop)

    def project(self):
        p = self.root / "shotcache.json"
        p.write_text(json.dumps(self.spec))
        return load_project(p)

    def respond(self, request, timeout):
        self.requests.append((request.full_url, {k.lower(): v for k, v in request.header_items()},
                              json.loads(request.data), timeout))
        if self.mode == "error":
            raise urllib.error.HTTPError(request.full_url, 500, "SECRET-RESPONSE", {}, io.BytesIO(b"private transcript"))
        if request.full_url == GEMINI_URL:
            data = json.dumps({"status": "completed", "steps": [{"type": "model_output", "content": [
                {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(wav_bytes()).decode()}]}]}).encode()
            if self.mode == "invalid":
                data = b'{"status":"failed","error":"TEST-GEMINI-KEY"}'
            if self.mode == "truncated":
                return Response(data[:5], "application/json", length=len(data))
            return Response(data, "application/json")
        if self.mode == "odd":
            return Response(b"abc", "audio/pcm")
        return Response(b"\x02\x00" * 32, "audio/pcm")

    def test_gemini_request_and_warm_offline_cache(self):
        p = self.project()
        self.assertEqual(plan(p)[0]["status"], "BUILD")
        self.assertFalse(self.requests)
        self.assertEqual(run(p)["status"], "failed")
        self.assertFalse(self.requests)
        result = run(p, allow_remote_tts=True)
        self.assertEqual(result["status"], "success", result)
        url, headers, body, timeout = self.requests[0]
        self.assertEqual(url, GEMINI_URL)
        self.assertEqual(headers["x-goog-api-key"], "TEST-GEMINI-KEY")
        self.assertNotIn("TEST-GEMINI-KEY", json.dumps(body))
        self.assertEqual(body["input"][0]["content"][0]["text"], "First line")
        self.assertEqual(body["input"][0]["content"][0]["annotations"][0]["style"], "cheerful")
        self.assertEqual(body["generation_config"]["speech_config"], [{"voice": "Kore"}])
        self.assertEqual(body["response_format"]["mime_type"], "audio/wav")
        self.assertEqual(timeout, 4)
        with wave.open(str(self.root / result["nodes"][0]["outputs"]["wav"]), "rb") as stream:
            self.assertEqual((stream.getframerate(), stream.getnframes()), (24000, 32))
        self.assertFalse((self.root / ".shotcache/pending/voice.json").exists())
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            self.assertEqual(run(p)["nodes"][0]["status"], "HIT")
        self.assertEqual(len(self.requests), 1)
        for f in (self.root / ".shotcache").rglob("*.json"):
            self.assertNotIn("TEST-GEMINI-KEY", f.read_text())
            self.assertNotIn("First line", f.read_text())

    def test_elevenlabs_provider_selection_and_pcm_conversion(self):
        a = self.spec["nodes"]["voice"]["action"]
        a.pop("style")
        a.update(provider="elevenlabs", model="eleven_v3", voice="ExampleVoice123",
                 voice_settings={"stability": 0.5, "speed": 1.0}, seed=42)
        p = self.project()
        result = run(p, allow_remote_tts=True)
        self.assertEqual(result["status"], "success", result)
        url, headers, body, _ = self.requests[0]
        self.assertEqual(url, ELEVENLABS_URL + "ExampleVoice123?output_format=pcm_24000")
        self.assertEqual(headers["xi-api-key"], "TEST-ELEVEN-KEY")
        self.assertEqual(body["model_id"], "eleven_v3")
        self.assertEqual(body["voice_settings"], {"stability": 0.5, "speed": 1.0})
        self.assertEqual(body["seed"], 42)
        with wave.open(str(self.root / result["nodes"][0]["outputs"]["wav"]), "rb") as stream:
            self.assertEqual((stream.getsampwidth(), stream.getframerate(), stream.getnframes()), (2, 24000, 32))
        self.assertEqual(run(p)["nodes"][0]["status"], "HIT")
        self.assertEqual(len(self.requests), 1)

    def test_independent_segments_and_provider_model_pins(self):
        import copy
        second = copy.deepcopy(self.spec["nodes"]["voice"])
        second["inputs"]["words"] = "other.txt"
        self.spec["nodes"]["voice_b"] = second
        p = self.project()
        self.assertEqual(run(p, allow_remote_tts=True)["status"], "success")
        self.assertEqual(len(self.requests), 2)
        (self.root / "other.txt").write_text("Edited second line")
        report = run(p, allow_remote_tts=True)
        self.assertEqual([r["status"] for r in report["nodes"]], ["HIT", "BUILT"])
        self.assertEqual(len(self.requests), 3)
        self.spec["nodes"]["voice_b"]["action"]["voice"] = "Aoede"
        self.assertEqual([r["status"] for r in run(self.project(), allow_remote_tts=True)["nodes"]], ["HIT", "BUILT"])
        self.assertEqual(len(self.requests), 4)

    def test_failed_or_truncated_response_blocks_automatic_rebill(self):
        for mode in ("truncated", "invalid", "error"):
            with self.subTest(mode=mode):
                self.mode = mode
                self.spec["nodes"]["voice"]["action"]["runtime"] = mode
                p = self.project()
                before = len(self.requests)
                failed = run(p, allow_remote_tts=True, retry_ambiguous=["voice"])
                self.assertEqual(failed["status"], "failed")
                self.assertNotIn("SECRET-RESPONSE", failed["error"])
                self.assertNotIn("TEST-GEMINI-KEY", failed["error"])
                self.assertEqual(len(self.requests), before + 1)
                self.assertEqual(plan(p)[0]["status"], "BLOCKED")
                self.assertEqual(run(p, allow_remote_tts=True)["status"], "failed")
                self.assertEqual(len(self.requests), before + 1)
                self.assertEqual(pending_jobs(p, check_server=True)[0]["remote"], "manual_provider_usage_check")
                self.assertEqual(len(self.requests), before + 1)
                with self.assertRaisesRegex(ShotCacheError, "only for ComfyUI"):
                    run(p, allow_remote_tts=True, resume_pending=["voice"])
                self.mode = "success"
                healed = run(p, allow_remote_tts=True, retry_ambiguous=["voice"])
                self.assertEqual(healed["status"], "success")
                self.assertEqual(len(self.requests), before + 2)

    def test_missing_key_and_empty_text_never_mark_or_call(self):
        p = self.project()
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            result = run(p, allow_remote_tts=True)
            self.assertIn("GEMINI_API_KEY", result["error"])
        (self.root / "speech.txt").write_text("   ")
        self.assertEqual(run(p, allow_remote_tts=True)["status"], "failed")
        self.assertFalse(self.requests)
        self.assertFalse((self.root / ".shotcache/pending/voice.json").exists())

    def test_no_redirects_and_invalid_manifest_fields(self):
        with self.assertRaisesRegex(ShotCacheError, "redirected"):
            NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com/")
        original = json.loads(json.dumps(self.spec))
        for field, value in (("voice", "../x"), ("provider", "arbitrary"), ("model", "https://example.com"),
                             ("style", ["instructions"]), ("seed", 5), ("api_key", "not allowed")):
            with self.subTest(field=field):
                self.spec = json.loads(json.dumps(original))
                self.spec["nodes"]["voice"]["action"][field] = value
                with self.assertRaises(ShotCacheError):
                    self.project()
        self.assertFalse(self.requests)

    def test_odd_pcm_response_is_never_cached(self):
        a = self.spec["nodes"]["voice"]["action"]
        a.pop("style")
        a.update(provider="elevenlabs", model="eleven_v3", voice="ExampleVoice123")
        self.mode = "odd"
        p = self.project()
        self.assertEqual(run(p, allow_remote_tts=True)["status"], "failed")
        self.assertEqual(plan(p)[0]["status"], "BLOCKED")
        self.assertEqual(len(self.requests), 1)
