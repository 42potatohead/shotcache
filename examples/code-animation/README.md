# Video-as-code starter: selectively rebuild animation shots

For a pipeline built around Python, Manim, Remotion, Three.js or a custom
renderer, use one command node per independently editable scene. This starter
renders three actual silent animations using a small Python renderer, FFmpeg
and ShotCache alone. No ComfyUI server, AI model, paid API or GPU is needed.
Replace the renderer with your own code as your project grows.

Prefer a hosted CPU notebook? [Open the runnable walkthrough in Colab](https://colab.research.google.com/github/42potatohead/shotcache/blob/main/examples/notebooks/shotcache-quickstart.ipynb), or [download the notebook](../notebooks/shotcache-quickstart.ipynb). It installs the pinned release in a temporary environment, verifies the example sources, and displays both rendered films and build reports. [Watch the render proof](../../docs/assets/quickstart/cache-proof.mp4) or [download the HTML preview](../../docs/assets/quickstart/preview.html) and open it locally.

![Recorded build statuses for three code-rendered shots and final assembly](../../docs/assets/code-animation-results.png)

In an installed 0.3.0 test on Linux, all four cold stages built, all four warm stages hit the cache, and changing a single scene built exactly two stages. The output was 72 frames at 320×180 and 12 fps. This tiny procedural render verifies graph behavior, not real-world rendering speed.

Requirements: Python 3.11+, FFmpeg with libx264, FFprobe and ShotCache 0.3.0.

From the repository root:

```sh
python -m pip install shotcache==0.3.0
python examples/code-animation/init.py orbit-project
shotcache run -f orbit-project/shotcache.json --allow-commands --json
shotcache export -f orbit-project/shotcache.json film:video orbit-first.mp4
```

The first build renders three two-second clips and joins them. Running the
same command again reuses all four cached artifacts. Edit only
`orbit-project/orbit02.json` (for example, the color), then run again and
export `orbit-second.mp4`. Only orbit02 and the final film rebuild.

The scaffold copies the editable render script into the project and declares
it as an input to all three shots. An edit to the shared script invalidates
all shots; an edit to one scene's settings affects only that scene. Each
command writes only to its staged output. The manifest uses a versioned
runtime input containing the selected FFmpeg path, hash, version and Python
version. After switching interpreters, regenerate a new project or update
the manifest command path; after changing FFmpeg, run:

```sh
python examples/code-animation/init.py orbit-project --refresh-runtime
```

For your own renderer, declare each material input (scripts, scene data,
fonts, assets, shader source, runtime/model version pins) and write outputs
to the provided paths. Trusted commands are **not sandboxed**. Keep secrets
out of manifests and cached artifacts. For remote paid generation, use
the explicit supported adapters or design an idempotent external adapter.
Do not run unknown manifests with `--allow-commands`.

See [external adapter protocol](../../docs/adapters.md) and
[production integrations](../../docs/production-integrations.md) for more
complex local AI and narration workflows.
