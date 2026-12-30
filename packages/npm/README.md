# ShotCache

Local-first incremental builds for creative media workflows. Make a change to a shot, narration segment or workflow and reuse the unaffected cached assets. Use it with an existing code-driven animation renderer or creative AI pipeline; it is not limited to ComfyUI. See the [current adoption guide](https://github.com/42potatohead/shotcache/blob/main/docs/adopting-existing-pipeline.md).

This npm distribution launches the **same ShotCache 0.3.0 Python CLI**. It includes the exact published universal Python wheel, verifies its SHA-256, and runs it directly in isolated Python. There are no npm dependencies, install scripts, hidden pip installations or Python environment changes.

## Requirements

- Node.js 18 or newer
- Python 3.11 or newer on PATH (set `SHOTCACHE_PYTHON` to the full interpreter path if needed)
- FFmpeg and FFprobe for media workflows; ComfyUI, Blender, Piper or your chosen TTS provider when the relevant actions are used

## Install and run

```sh
npm install -g shotcache
shotcache --version
shotcache demo my-project
```

Or use `npx shotcache@0.3.0 --help` without a global install. Use npm or pip to install the CLI, not both globally into the same PATH.

ShotCache is not a JavaScript SDK. For a Python library or a Python-only CLI, install `shotcache==0.3.0` from [PyPI](https://pypi.org/project/shotcache/).

See the [project documentation](https://github.com/42potatohead/shotcache) and [changelog](https://github.com/42potatohead/shotcache/blob/v0.3.0/CHANGELOG.md) for workflow import, resource budgets, verified cache transfer, local dashboard and other features.

MIT license.
