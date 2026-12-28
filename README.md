# ShotCache

![ShotCache: local-first incremental builds for creative media](docs/assets/banner.png)

**Build only the media that changed.**

ShotCache is an experimental, local-first build tool for creative media and AI
pipelines. Keep your existing generation tools. Define the artifacts they
produce and how they depend on one another; ShotCache reuses verified outputs
and rebuilds only what needs to change.

**Status: pre-alpha prototype.** The name is provisional, nothing is registered
or published on PyPI yet. The local FFmpeg path is exercised end to end. The
optional ComfyUI adapter is tested against a local mock, not a live GPU.

## See it work

![Animated visualization of a real ShotCache build: initial render, cache hits, selective shot rebuild, failed stage, and resume](docs/assets/demo.gif)

This 12-second animation visualizes results recorded by the included ten-shot
FFmpeg demo. Edit one shot and nine of twelve stages are reused; after a
deliberate failure, the retry reuses all ten completed shots. The timings are
from one local synthetic run, not a GPU-generation benchmark.

[Watch the MP4](docs/assets/demo.mp4) · [Static preview](docs/assets/demo-still.png) · [Recorded stage results](docs/assets/demo-data.json) · [Run the demo](#try-it-locally)

## Try it locally

Python 3.11+; install FFmpeg and ffprobe for the real media demo. The core has
no third-party Python runtime dependencies.

```sh
python -m pip install .
shotcache --version
python examples/ten-shots/demo.py demo-run
```

The demo creates ten original synthetic color clips, assembles them into a
silent five-second MP4, changes one shot, intentionally fails a later step,
and resumes. A new directory is required, so your existing files won't be
overwritten. Review `demo-run/film.mp4` and the five JSON reports. The synthetic
demo is an engineering proof, not a benchmark of model generation speed.

```sh
shotcache plan -f demo-run/shotcache.json
shotcache run -f demo-run/shotcache.json --allow-commands
shotcache report -f demo-run/shotcache.json
```

The demo uses a small, explicitly trusted Python command to exercise failure
and recovery. Ordinary built-in FFmpeg actions do not require this flag.

## A small pipeline

Create `shotcache.json`:

```json
{
  "version": 1,
  "nodes": {
    "establish": {
      "action": {
        "type": "ffmpeg.color",
        "color": "#164d65",
        "width": 320,
        "height": 180,
        "fps": 24,
        "seconds": 1
      },
      "outputs": {"clip": "establish.mp4"}
    },
    "closing": {
      "action": {
        "type": "ffmpeg.color",
        "color": "#df7546",
        "width": 320,
        "height": 180,
        "fps": 24,
        "seconds": 1
      },
      "outputs": {"clip": "closing.mp4"}
    },
    "film": {
      "needs": ["establish", "closing"],
      "action": {
        "type": "ffmpeg.concat",
        "clips": ["establish:clip", "closing:clip"]
      },
      "outputs": {"video": "film.mp4"}
    }
  }
}
```

```sh
shotcache plan                 # BUILD/HIT/WAIT; reads data, never queues work
shotcache run                  # executes and creates a project-local cache
shotcache run film             # exactly this target plus its prerequisites
shotcache report --json        # actual last-run status, timings, artifact paths
```

Open the final artifact at the path printed next to `film`. It lives in
`.shotcache/objects/<key>/artifacts/film.mp4`. Copy it out for editing or sharing;
modifying a cache artifact invalidates that cache object. Changing only the
closing color rebuilds that shot and (when its output changes) the film. The
unchanged establishing shot remains a cache hit.

### Existing tools as actions

A command can consume declared local files and prior artifacts:

```json
{
  "needs": ["establish"],
  "inputs": {"script": "scripts/process.py", "settings": "settings.json"},
  "outputs": {"result": "processed.mp4"},
  "action": {
    "type": "command",
    "argv": ["python", "{input:script}", "{input:settings}", "{dep:establish:clip}", "{output:result}"],
    "timeout": 300
  }
}
```

Input paths are relative to the manifest directory; output values are simple
filenames. Node and input/output labels are case-insensitive-unique portable
identifiers. References occupy whole argument tokens; no shell, glob expansion,
or string interpolation. Declare all material inputs (including scripts) and
make retries safe. An arbitrary command is powerful and **not sandboxed**: run
only manifests you trust, with `--allow-commands`. Subprocess logs are not
stored by default to reduce accidental credential capture.

### Optional local ComfyUI adapter

Point at a running numeric loopback server using an API-format workflow export.
This example requires that the workflow already uses saved output node ID
`"9"` and that its models are present on the server:

```json
{
  "version": 1,
  "nodes": {
    "keyframe": {
      "inputs": {"workflow": "keyframe-api.json"},
      "outputs": {"image": "keyframe.png"},
      "action": {
        "type": "comfyui",
        "endpoint": "http://127.0.0.1:8188",
        "workflow": "workflow",
        "output_node": "9",
        "runtime": "REPLACE_WITH_YOUR_COMFYUI_NODE_MODEL_VERSION_FINGERPRINT",
        "timeout": 600
      }
    }
  }
}
```

Use `shotcache run --allow-comfyui` to opt in to submitting a trusted local
workflow. The prototype retrieves exactly one saved media file from that output
node; its extension must match the declared output. The workflow's referenced
assets must already exist on the server. Change the runtime identifier when
model files, custom nodes, or server settings change, and keep credentials out
of the manifest. No live GPU test or bit-identical cross-device guarantee.

If a submission fails or the process dies, ShotCache **will not automatically
submit again**. Inspect the server's actual queue/history and only if safe,
explicitly pass `--retry-ambiguous keyframe --allow-comfyui`. A local workflow
can call external providers through its custom nodes; ShotCache cannot prevent
that.

## Why another build tool?

General tools like Make and DVC already handle dependency scheduling and
caching. ShotCache's intended niche is creative workflows: explicit media
artifacts, lightweight adapters, readable plans, verified results, and safe
handling of expensive or interrupted generation jobs. This prototype is the
starting point, not a reinvention of a mature general-purpose scheduler.

Read [architecture and safety boundaries](docs/architecture.md) for cache
semantics, limitations and security considerations. Review
[contributing](CONTRIBUTING.md) for the workflow.

## Roadmap

- Test with real user projects (ComfyUI + FFmpeg and custom local scripts);
  refine the manifest before stabilizing it.
- Real image/video transforms and more robust media compatibility validation.
- Recover previously submitted ComfyUI jobs by prompt ID without resubmission.
- Explain cache and artifact changes in a visual report; measure actual
  provider time/cost where safe and available.
- Explicit artifact export and safe cache storage cleanup/deduplication.
- Independent adapters (Diffusers, local TTS, Blender) and parallel execution.

## Tests

```sh
python -m unittest discover -s tests -v
```

The test suite exercises cache invalidation, integrity, failure and process-kill
recovery, path safety, opt-in network behavior, loopback API handling, and real
FFmpeg media. FFmpeg tests skip if ffmpeg or ffprobe are missing; ComfyUI needs
no GPU or external network for its mocked tests.

MIT licensed. See [LICENSE](LICENSE).
