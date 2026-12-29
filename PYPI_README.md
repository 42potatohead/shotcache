# ShotCache

**Build only the media that changed.** ShotCache is a local-first incremental build tool for creative media and AI pipelines.
It reuses verified artifacts and rebuilds only the work that needs to change.

![ShotCache](https://raw.githubusercontent.com/42potatohead/shotcache/main/docs/assets/banner.png)

- Plan, run and report on a versioned artifact graph.
- Produce still-image clips, normalize MP4s and concatenate compatible footage.
- Export verified cached results to independent files.
- Inspect storage usage and dry-run quarantine cleanup.
- Alpha preview: reusable ComfyUI inputs, Blender frames, local Piper
  voiceovers, optional user-key Gemini/ElevenLabs speech, and independent WAV
  narration assembly and MP4 muxing.
- Alpha preview: a self-contained `shotcache demo NEW_DIRECTORY`
  command, portable HTML reports, read-only pending-job diagnostics and
  advisory retention planning (no automatic eviction).
- Resume collection of previously acknowledged local ComfyUI jobs without
  submitting the same job again.

**Alpha preview (0.2.0a1):** This is not a stable release. The
local production workflow adapters were exercised with real CPU Blender,
ComfyUI, Piper and FFmpeg. Hosted speech providers are mock-tested; real GPU
validation remains pending. Install `shotcache==0.2.0a1` with Python 3.11+.
The optional `shotcache demo demo-run` command uses only FFmpeg/ffprobe
and saves local build reports to a new directory. No paid provider API is
called without explicit opt-in.

**Requirements:** Python 3.11+; FFmpeg/ffprobe are needed for media actions.
ComfyUI integration is optional. Only run trusted manifests and workflows.
Command actions may execute arbitrary software; ShotCache is not a sandbox.

See the [project README and quickstart](https://github.com/42potatohead/shotcache/tree/v0.2.0a1),
[examples](https://github.com/42potatohead/shotcache/tree/v0.2.0a1/examples),
[architecture and limitations](https://github.com/42potatohead/shotcache/blob/v0.2.0a1/docs/architecture.md),
and [roadmap](https://github.com/42potatohead/shotcache/blob/v0.2.0a1/ROADMAP.md).

MIT licensed. Report reproducible issues without private project inputs
or credentials in the [issue tracker](https://github.com/42potatohead/shotcache/issues).
