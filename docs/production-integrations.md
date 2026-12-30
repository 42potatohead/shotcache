# Production integrations

Use your own existing assets, trusted local programs, and ComfyUI API exports.
The engine is sequential by default. Use `--jobs N` for independent nodes. One expensive action is allowed by default; additional slots require explicit scheduling budgets as described in [architecture](architecture.md#declared-resource-budgets). Remote workers and service authentication are separate milestones. No inference benchmark is implied.

## Code-driven animation and arbitrary renderers

The [video-as-code starter](../examples/code-animation/README.md) scaffolds an editable three-shot project with external command nodes and a final FFmpeg assembly. Use the same pattern for your existing Python, Manim, Remotion, Three.js or other renderer: declare every material script, scene, asset, configuration and toolchain pin; write each shot to its staged output. No ComfyUI server is required. See [adopting an existing pipeline](adopting-existing-pipeline.md) for target-only previews and staged migration.

## Reuse one ComfyUI graph for multiple shots

Export the workflow in **API format** from ComfyUI, not the editor JSON.
Inspect its node IDs and literal fields locally:

```sh
shotcache comfy-inspect workflows/image-api.json
shotcache comfy-inspect workflows/image-api.json --json
```

The command makes no requests and omits input values (including prompts).
It identifies fields by ID and type; it does not infer which output nodes
actually save files. Choose the ID of a node that produces one saved output.

Each shot uses the same graph, a separate declared prompt text file, and its
own bindings. Replace the example node IDs with those in your export:

```json
{
  "inputs": {
    "workflow": "workflows/image-api.json",
    "prompt": "shots/shot01.txt",
    "reference_revision": "shots/shot01-reference.sha256"
  },
  "outputs": {"image": "shot01.png"},
  "action": {
    "type": "comfyui",
    "endpoint": "http://127.0.0.1:8188/api",
    "workflow": "workflow",
    "output_node": "9",
    "runtime": "your-server-model-node-version-fingerprint",
    "bindings": [
      {"node": "6", "input": "text", "text_input": "prompt"},
      {"node": "3", "input": "seed", "value": 12345}
    ]
  }
}
```

This is a node definition inside the version-1 manifest's `nodes` object.
The runtime must pin your actual server, models, custom nodes and settings.
The optional reference-revision file is an ordinary declared hash input: keep
it synchronized with the separately installed server-side asset. ShotCache
does not upload assets, automatically fingerprint remote model files or
verify that the reference revision matches what's on the server. Omit this
input if no reference is used. Change the runtime pin or declared input when
the server-side asset changes.

Bindings may replace existing literal string, number and boolean fields with
compatible types; strings can also come from a declared UTF-8 text file
(maximum 1 MiB). Connections cannot be replaced. Missing fields, duplicate
bindings, non-scalar values and malformed text are rejected before a POST.
The original workflow is unchanged. Changing the shared graph invalidates
all dependent shots; changing one prompt or seed invalidates that shot only.
A prompt or model pin change prevents resuming a receipt for a different
recipe. Use the existing explicit collection/retry options for interrupted jobs.

## Render Blender frames independently

Install Blender separately and put its executable on PATH. Save a trusted
.blend scene with the desired camera, renderer, lighting and render settings;
**pack referenced assets** before saving. Relative external data may be
unavailable in the isolated staging copy; linked libraries, external
simulation caches and arbitrary external files are not managed by this adapter.
Create one node per desired frame, using the same packed scene:

```json
{
  "inputs": {"scene": "scenes/sequence.blend"},
  "outputs": {"image": "frame0012.png"},
  "action": {
    "type": "blender.frame",
    "scene": "scene",
    "frame": 12,
    "threads": 4,
    "runtime": "blender-version-engine-device-addons",
    "timeout": 3600
  }
}
```

The existing scene render engine determines CPU/GPU behavior; `threads`
sets the Blender command-line thread count, not a GPU allocation.
Blender opens the copied scene in background mode with factory startup
and automatic Python execution disabled, writes one PNG inside staging,
and publishes it only when the process succeeds and a PNG was produced.
It still executes a trusted program with host access, and Blender scenes can
specify additional output paths (e.g. compositor file outputs). Only use
trusted packed scenes without unexpected external writes; pass
`shotcache run --allow-commands` deliberately.

Use the output with `ffmpeg.still`, or export verified frames independently.
This is a single-frame render adapter, not yet an animation-range importer
or automatic video-sequence assembler. Changing the .blend invalidates each
declared frame; changing one node's frame number invalidates just that node.

## Local Piper narration

Install the separate local [Piper CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md)
(`pip install piper-tts` in your tool environment; ensure `piper` is on PATH).
Supply a trusted local voice ONNX file and its JSON configuration, downloaded
under the voice's license. Standard eSpeak phonemizer models are supported;
voices requiring extra phonemizer model downloads are not supported. ShotCache
does not fetch voice models, send text to a hosted provider, or bundle Piper.
Piper itself is a separately installed executable and not a sandbox. This
adapter was exercised with Piper 1.9.3 on CPU. Pin the actual versions of Piper,
ONNX Runtime and other environment settings.

```json
{
  "inputs": {
    "text": "narration/shot01.txt",
    "model": "voices/voice.onnx",
    "config": "voices/voice.onnx.json"
  },
  "outputs": {"audio": "narration.wav"},
  "action": {
    "type": "piper.tts",
    "text": "text",
    "model": "model",
    "config": "config",
    "runtime": "piper-1.9.3-onnxruntime-cpu",
    "length_scale": 1.0,
    "timeout": 120
  }
}
```

One cacheable WAV per narration segment; optional integer `speaker` for
multi-speaker models. Model/config/text hashes are included in the recipe.
The adapter accepts nonempty UTF-8 text up to 1 MiB, uses explicit absolute
snapshot file paths, and rejects empty, malformed or truncated PCM WAV output.
Requires `--allow-commands`. Text and model files are copied into staging
for each miss, so large models can use additional disk space and startup
time. Cache hits reuse the verified WAV without loading the voice model.
Speech synthesis may be nondeterministic; cache hits preserve actual audio
bytes rather than claiming deterministic inference.

## Assemble narration and picture

Join WAV results in shot order using the new audio-only action. Audio is
converted to mono signed 16-bit PCM at the selected sample rate:

```json
{
  "needs": ["shot01_voice", "shot02_voice"],
  "outputs": {"audio": "narration.wav"},
  "action": {
    "type": "ffmpeg.concat-audio",
    "clips": ["shot01_voice:audio", "shot02_voice:audio"],
    "sample_rate": 48000
  }
}
```

Keep the silent picture assembly independent and add the voice track as a
separate final step. This replaces existing audio, copies the video stream,
encodes narration to AAC, and uses the picture's duration: short narration
is silence-padded and long narration is **trimmed**. The `duration` field
must explicitly be `"video"`. Review narration timing first (clipping long
narration can cut off speech); this is not automatic shot-by-shot alignment.

```json
{
  "needs": ["picture", "narration"],
  "outputs": {"video": "film.mp4"},
  "action": {
    "type": "ffmpeg.narrate",
    "video": {"dependency": "picture:video"},
    "audio": {"dependency": "narration:audio"},
    "duration": "video"
  }
}
```

Both input/dependency source forms are accepted for narration video and audio
(MP4 and WAV only). If just the words of one shot change, picture assets remain
hits and only that voice, combined audio and final mux need rebuilding.
If just a picture changes, the existing voice tracks remain hits. Export the
latest verified film to a new path:

```sh
shotcache plan
shotcache run --allow-comfyui --allow-commands
shotcache report --html > report.html
shotcache export film:video film.mp4
```

Actual CPU integrations were exercised with local Blender, Piper, ComfyUI
(model-free nodes), and FFmpeg. The exact 0.2.0 wheel also passed model-free
ComfyUI recovery on Windows RTX 3060 Laptop GPU (CUDA 12.6), with one recovery
submission, all warm cache hits, and selective rebuilding after a binding edit.
Native Blender/Piper integrations on Windows/macOS and production diffusion or
custom-node GPU workflows have not been validated.

## Bring your own hosted TTS provider

Local Piper is optional. The `tts.remote` action uses your own API account
and exchanges only the declared narration text and explicit voice settings
with the selected provider. It uses documented HTTPS APIs, not a web session,
subscription login, or shared ShotCache service. Your provider's billing and
data handling policies apply. The user must supply a working API key; a
consumer AI subscription alone does not necessarily grant API credits.

Set the provider's API key in your local environment or secret manager, never
in a manifest, input file, runtime pin, or cached artifact. The supported
environment variables are `GEMINI_API_KEY` and `ELEVENLABS_API_KEY`.
The examples below use public model names and placeholder voice identifiers.
The exact provider and model must be available to your account.

**Gemini** uses the [single-speaker Interactions API](https://ai.google.dev/gemini-api/docs/speech-generation),
requesting WAV audio. Verbatim transcript comes from a .txt input, optional
style is a separate delivery instruction. Choose a normal supported voice ID
(not a secret voice key).

```json
{
  "inputs": {"text": "narration/shot01.txt"},
  "outputs": {"audio": "shot01.wav"},
  "action": {
    "type": "tts.remote",
    "provider": "gemini",
    "text": "text",
    "model": "gemini-3.8-flash-tts",
    "voice": "Kore",
    "style": "warm and conversational",
    "runtime": "gemini-account-voice-revision-1"
  }
}
```

**ElevenLabs** uses the [speech conversion API](https://elevenlabs.io/docs/api-reference/text-to-speech/convert/),
requesting 24 kHz PCM and saving a standard mono WAV. Use your account's
actual voice ID and TTS model. Optional `voice_settings` support stability,
similarity_boost, style, use_speaker_boost and speed; optional seed is
a best-effort generation parameter, not an inference determinism guarantee.

```json
{
  "inputs": {"text": "narration/shot02.txt"},
  "outputs": {"audio": "shot02.wav"},
  "action": {
    "type": "tts.remote",
    "provider": "elevenlabs",
    "text": "text",
    "model": "eleven_v3",
    "voice": "YOUR_VOICE_ID",
    "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
    "runtime": "elevenlabs-account-voice-revision-1"
  }
}
```

Review the plan, then explicitly authorize network generation:

```sh
shotcache plan
shotcache run --allow-remote-tts
```

A cold or changed remote segment requires `--allow-remote-tts`. Verified
cache hits do not require credentials or the flag and make no provider
requests. Changing text, provider, voice, model, settings or runtime pin
invalidates that segment. Runtime pin is a non-secret revision label for
account-specific voice/model settings; API keys are intentionally excluded
from the cache. If account or custom voice settings change without changing
the manifest, update the pin.

ShotCache does not retry a remote TTS POST automatically. It stores a
local, secret-free receipt before submission. A lost response, malformed or
incomplete audio, or interrupted run leaves the node blocked; inspect the
provider's usage/billing and request history before explicitly accepting
the risk of duplicate charges:

```sh
shotcache pending
shotcache run voice_node --allow-remote-tts --retry-ambiguous voice_node
```

The current synchronous APIs do not expose a supported collection-only
operation in ShotCache. Pending diagnostics do not contact the speech
provider. Failed responses never become reusable artifacts. HTTP requests
use fixed HTTPS endpoints, do not follow redirects, and do not inherit proxies.
Provider error bodies are not persisted or displayed; requests are bounded
to 64 KiB UTF-8 text and a 64 MiB audio response. The APIs may additionally
impose model-specific limits. No provider billing data is treated as a
confirmed charge estimate.

For another TTS engine, use the existing `command` action with a trusted
local wrapper accepting declared text and writing a WAV to the declared
output. The command mechanism does not forward arbitrary environment
credentials; the wrapper can use its own separately configured credential
manager. Do not put API keys in script code or input files. Its retry and
network behavior are the wrapper's responsibility; the built-in paid-speech
receipt protections apply only to `tts.remote`.

The provider-specific request shapes, response parsing, cache/receipt behavior,
credential handling and failed responses were tested with mocked HTTPS
transport. No live paid API requests, user API keys, or provider account
access were used. Live provider validation remains a later release check.

## Import an API workflow

Export a trusted ComfyUI graph in API format (not the editor JSON), then scaffold a new project:

```sh
shotcache comfy-inspect workflow.json
shotcache comfy-import workflow.json my-project --runtime comfy-local-v1 --shots 3 --text 6:text --seed 3:seed
shotcache plan -f my-project/shotcache.json
shotcache run -f my-project/shotcache.json --allow-comfyui
```

Replace `6:text` and `3:seed` with actual literal fields from your graph.
The importer copies the complete workflow, creates one independent DAG node per shot,
and externalizes explicitly selected text fields to independent UTF-8 files.
An optional seed selector increments the original seed per shot. Without a changed
binding, identical recipes intentionally share a cache object. A single SaveImage
node is detected automatically; other or multiple save nodes require
`--output-node ID --output filename.ext`. The importer never contacts ComfyUI,
downloads models or overwrites an existing directory. Runtime/model pins and
server-side assets remain your responsibility.

For other trusted tools, see the [external adapter protocol](adapters.md).

### 0.3.0 validation

The exact 0.3.0 wheel was tested with an isolated local ComfyUI 0.50.0 CUDA runtime (PyTorch 2.14.1+cu126, NVIDIA RTX 3060 Laptop GPU). The model-free smoke verified acknowledged-job recovery, a 12-frame video, imported independent shots, selective rebuilds, five isolated history entries, and declared GPU budget admission. It did not test diffusion models, actual VRAM caps or live hosted TTS.
