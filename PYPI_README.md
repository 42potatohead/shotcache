# ShotCache

**Build only the media that changed.** ShotCache is an local-first incremental build tool for creative media and AI pipelines.
It reuses verified artifacts and rebuilds only the work that needs to change.

![ShotCache](https://raw.githubusercontent.com/42potatohead/shotcache/main/docs/assets/banner.png)

- Plan, run and report on a versioned artifact graph.
- Produce still-image clips, normalize MP4s and concatenate compatible footage.
- Export verified cached results to independent files.
- Inspect storage usage and dry-run quarantine cleanup.
- Resume collection of previously acknowledged local ComfyUI jobs without
  submitting the same job again.

**Requirements:** Python 3.11+; FFmpeg/ffprobe are needed for media actions.
ComfyUI integration is optional. Only run trusted manifests and workflows.
Command actions may execute arbitrary software; ShotCache is not a sandbox.

See the [project README and quickstart](https://github.com/42potatohead/shotcache),
[examples](https://github.com/42potatohead/shotcache/tree/main/examples),
[architecture and limitations](https://github.com/42potatohead/shotcache/blob/main/docs/architecture.md),
and [roadmap](https://github.com/42potatohead/shotcache/blob/main/ROADMAP.md).

MIT licensed. Report reproducible issues without private project inputs
or credentials in the [issue tracker](https://github.com/42potatohead/shotcache/issues).
