# Changelog

## 0.1.0a1 (alpha preview)

Initial local-first incremental build preview. The manifest and cache format
are experimental; back up creative project inputs before upgrading.

- Versioned JSON DAG, deterministic target selection, verified cache hits,
  selective rebuilds, atomic staging, crash recovery and last-run reports.
- Explicit artifact export to independent files with atomic no-overwrite
  publication.
- FFmpeg solid-color clips, still-to-video clips, MP4 normalization and
  metadata validation for concatenation. Built-ins are silent.
- Optional loopback ComfyUI adapter; acknowledged prompt collection can be
  resumed explicitly without submitting a replacement. Compatible with both
  /api and legacy unprefixed loopback routes. No automatic retry
  of a potentially submitted job.
- Windows artifact flushing compatibility.
- Real ten-shot and mixed-media examples.

Limitations: sequential, local-only execution; no cache eviction, remote
worker, general-purpose editor, auth integration, or live GPU model guarantee.
Command execution and ComfyUI submissions require explicit opt-in; ShotCache
is not a sandbox. See docs/architecture.md for the trust boundary.
