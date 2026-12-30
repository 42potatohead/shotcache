# ShotCache

**Build only the media that changed.** ShotCache is a local-first incremental build tool for creative media and AI pipelines.
It reuses verified artifacts and rebuilds only the work that needs to change. You can keep your existing Python animation scripts, procedural renderers or local AI tools: independently cache each scene and preview only the shot you are editing. See the [current adoption guide](https://github.com/42potatohead/shotcache/blob/main/docs/adopting-existing-pipeline.md).

![ShotCache](https://raw.githubusercontent.com/42potatohead/shotcache/main/docs/assets/banner.png)

- Plan, run and report on a versioned artifact graph.
- Produce still-image clips, normalize MP4s and concatenate compatible footage.
- Export verified cached results to independent files.
- Inspect storage usage and dry-run quarantine cleanup.
- reusable ComfyUI inputs, Blender frames, local Piper
  voiceovers, optional user-key Gemini/ElevenLabs speech, and independent WAV
  narration assembly and MP4 muxing.
- a self-contained `shotcache demo NEW_DIRECTORY`
  command, portable HTML reports, read-only pending-job diagnostics and
  advisory retention planning (no automatic eviction).
- Resume collection of previously acknowledged local ComfyUI jobs without
  submitting the same job again.

**0.3.0:** Import trusted ComfyUI API workflows into independent cached shot
nodes; execute custom adapters through the versioned local JSON contract
with explicit opt-in; declare resource budgets with `--cpu-slots`,
`--gpu-mib` and `--expensive-slots`; inspect builds in the read-only local
`shotcache dashboard`; and explicitly evict or transfer verified cached
artifacts. Resource budgets are scheduling declarations, not hard hardware
limits. Cache eviction is dry-run by default. See the project README for
commands and limitations.

**0.2.0:** Bounded parallel builds via `shotcache run --jobs N`, default
sequential. CPU-only FFmpeg can overlap one expensive action; other GPU,
hosted or arbitrary trusted actions are conservatively serialized within a
build. Local production adapters have real CPU coverage. Hosted Gemini and
ElevenLabs speech remain experimental (mock transport tests only). See
release notes for model-free GPU validation and platform coverage.
The optional `shotcache demo demo-run` command uses only FFmpeg/ffprobe
and saves local build reports to a new directory. No paid provider API is
called without explicit opt-in.

**Requirements:** Python 3.11+; FFmpeg/ffprobe are needed for media actions.
ComfyUI integration is optional. Only run trusted manifests and workflows.
Command actions may execute arbitrary software; ShotCache is not a sandbox.

See the [project README and quickstart](https://github.com/42potatohead/shotcache/tree/v0.3.0),
[examples](https://github.com/42potatohead/shotcache/tree/v0.3.0/examples),
[architecture and limitations](https://github.com/42potatohead/shotcache/blob/v0.3.0/docs/architecture.md),
and [roadmap](https://github.com/42potatohead/shotcache/blob/v0.3.0/ROADMAP.md).

MIT licensed. Report reproducible issues without private project inputs
or credentials in the [issue tracker](https://github.com/42potatohead/shotcache/issues).
