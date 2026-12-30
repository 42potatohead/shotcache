# Adopt ShotCache without replacing your renderer

For video-as-code, procedural animation, or local AI pipelines, the expensive
part is often a single image, scene, render, or voice segment. You don't need
to migrate an entire project to start caching it. Pick one slow, independently
editable output and give ShotCache its inputs.

## 1. Find the natural build boundaries

An existing pipeline might work like this:

```text
scene scripts + settings + assets -> independent shot videos
narration text + voice revision -> independent audio segments
shot videos -> picture assembly
audio segments -> narration assembly
picture + narration -> finished video
```

Keep the current renderer and generators. Make one node for each output
that can be independently produced. Avoid creating a node for every internal
function: a good boundary is an expensive artifact with clear upstream
dependencies and a predictable output.

Changing the words in one narration segment should not invalidate all
visuals. Changing a shared shader or font may legitimately invalidate many
shots. Editing an assembly transition should not force a generator to run
again. Make those dependency relationships explicit.

## 2. Start with one trusted command

First identify the existing renderer's arguments. Suppose it accepts a scene
settings file and an output filename. It must read its declared inputs and
write the staged output, not a hard-coded path in your project.

A single node in the manifest can look like this:

```json
{
  "version": 1,
  "nodes": {
    "shot02": {
      "inputs": {
        "renderer": "render.py",
        "settings": "shot02.json",
        "runtime": "runtime.json"
      },
      "action": {
        "type": "command",
        "argv": [
          "python",
          "{input:renderer}",
          "{input:settings}",
          "{input:runtime}",
          "{output:clip}"
        ],
        "timeout": 120
      },
      "outputs": {"clip": "clip.mp4"},
      "resources": {"cpu": 1}
    }
  }
}
```

This is a pattern, not a working renderer on its own. Match the argument order
to the executable you actually use. The [runnable code-animation starter](../examples/code-animation/README.md)
implements this shape with a portable Python renderer and a runtime file that
records the selected FFmpeg binary, its hash/version, and Python version.

Inputs are relative to the manifest directory. The placeholders are whole
argument tokens and resolve to staged snapshots; they are not shell
interpolation. If your existing script reads assets relative to itself or
assumes a working directory, make its file paths explicit as arguments or
use a small trusted wrapper. Do not point it at private or mutable files
without declaring them.

## 3. Preview a single shot, then assemble the film

Run this experiment with the published 0.3.0 package, a local Python 3.11+
interpreter, FFmpeg with libx264 and FFprobe. From the ShotCache repository:

```sh
python -m pip install shotcache==0.3.0
python examples/code-animation/init.py my-film
shotcache plan -f my-film/shotcache.json
shotcache run -f my-film/shotcache.json orbit02 --allow-commands --json
shotcache export -f my-film/shotcache.json orbit02:clip preview.mp4
shotcache run -f my-film/shotcache.json film --allow-commands --json
shotcache export -f my-film/shotcache.json film:video first-film.mp4
```

Open `preview.mp4`. You get a two-second preview before building the entire
six-second film. Change the color in `my-film/orbit02.json` (for example, to
`[235, 174, 85]`), then:

```sh
shotcache plan -f my-film/shotcache.json
shotcache run -f my-film/shotcache.json orbit02 --allow-commands --json
shotcache export -f my-film/shotcache.json orbit02:clip preview-edited.mp4
shotcache run -f my-film/shotcache.json film --allow-commands --json
shotcache export -f my-film/shotcache.json film:video edited-film.mp4
```

In a verified Linux run using the published 0.3.0 wheel, the stages were:

| Operation | orbit01 | orbit02 | orbit03 | film |
| --- | --- | --- | --- | --- |
| Single-shot preview | Not run | BUILT | Not run | Not run |
| Assemble full film | BUILT | HIT | BUILT | BUILT |
| Edit and preview orbit02 | Not run | BUILT | Not run | Not run |
| Assemble edited film | HIT | HIT | HIT | BUILT |

FFprobe confirmed the edited shot is two seconds and the assembled film six
seconds. This is an actual selective-build check using procedural media, not
a benchmark of AI or production rendering speed. A changed recipe may still
produce identical bytes, in which case downstream artifacts can be reused.

The manifest can grow from one shot to an entire project. Each shot can use
its own action type (trusted command, Blender frame, ComfyUI import, TTS, or
verified external adapter). Export writes an independent copy and refuses to
overwrite an existing destination. ShotCache stages declared inputs and does not run actions merely because
you request a plan. A trusted command can still write host files, so check
its implementation before enabling it.

## 4. Make the cache trustworthy

Before pointing ShotCache at a real project, pin material dependencies:

- Source code, templates, scene files, reference images, fonts, shader inputs,
  prompt text, generation settings and explicit seeds when used.
- Model, toolchain and adapter versions plus externally installed asset
  revisions. An opaque runtime pin must change when the environment changes;
  ShotCache cannot discover all external dependencies automatically.
- A separate output per independently cacheable artifact. Declare dependencies
  when a downstream command consumes an earlier artifact.

If a node unexpectedly hits after a source change, check whether the changed
file is missing from the inputs. If it unexpectedly rebuilds, use
`shotcache plan --json` to inspect the reason, then check shared inputs,
runtime revisions and artifact verification. Use a fresh output name for
each export; never edit the cache directly.

Commands and adapters are trusted, not sandboxed. Review their source and use
the explicit opt-in flags. For hosted generation, do not put API keys in
manifests or cached files. An external adapter must handle ambiguous network
failures itself; a generic command is not automatically idempotent. Use the
[production integrations](production-integrations.md) for built-in provider
semantics, the [adapter contract](adapters.md) for custom executables, and
the [architecture reference](architecture.md) for cache and recovery behavior.

## 5. Where to ask for help

If you adapt ShotCache to a real project, share a minimal sanitized manifest
and the observed versus expected build statuses in
[GitHub Issues](https://github.com/42potatohead/shotcache/issues). You do not
need to publish your source, paid API keys, prompts, models or private media.
Useful feedback includes a missing integration, an incorrect invalidation,
or a workload whose resource estimates aren't well served by the current CLI.
