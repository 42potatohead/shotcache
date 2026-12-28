# ShotCache roadmap

ShotCache exists to avoid redoing creative work that is already complete.
The core promise is a dependable local cache that fits an existing pipeline,
not another editor or a hosted generation service.

## v0.1: useful local preview

- [x] Versioned manifest, dependency graph, plan/run/report CLI.
- [x] Hash-verified artifacts, selective rebuilding, interruption recovery.
- [x] Real FFmpeg demo and mock-tested opt-in ComfyUI adapter.
- [x] Explicit, verified artifact export without rerunning actions.
- [x] Validate alpha installed wheel and platform matrix (Linux, Windows, macOS).
- [x] Practical still-to-video and MP4 normalization actions; reject incompatible
  concatenation inputs with a metadata preflight.
- [x] Document and execute a model-free ComfyUI + FFmpeg recovery workflow
  on a real local CPU server.
- [ ] Validate the same workflow on a live GPU; retain CPU and mock tests.
- [x] Publish a tagged pre-release after checking package-name availability,
  install from its packaged wheel in a clean environment and document
  upgrade/uninstall. No registry publication before maintainer approval.

Stable 0.1 release preparation:
- [x] Reject malformed manifests/reports cleanly; reject cache hardlinks and
  Windows reparse points.
- [x] Never commit a truncated ComfyUI artifact; preserve its receipt for resume.
- [x] Cache storage usage and dry-run/explicit quarantine-only cleanup.
- [ ] Re-run installed-wheel matrix with FFmpeg available on every OS.
- [ ] Verify a real model-free GPU recovery workflow.
- [ ] Review candidate and publish new immutable 0.1.0 artifacts to GitHub/PyPI.

Release gate: all supported matrix jobs pass, clean installation works, demo
rebuild and recovery are reproducible, and documentation states verified
limitations. Do not imply GPU validation until a real run is recorded.

## v0.2: reliable expensive jobs

- [x] Explicit collection of a previously acknowledged ComfyUI prompt with
  the same recipe key, without duplicate submission (real CPU server and mock-tested).
- [ ] Distinguish running, failed and lost server jobs in a richer report;
  test acknowledged recovery on a live server.
- [x] Explicit cache usage report with byte counts; dry-run, then opt-in
  quarantine-only cleanup under the project lock.
- [ ] Safe retention policy for old successful cache objects and orphaned stages;
  never delete pending work or active outputs.
- [ ] Human-readable reasons for cache hits/misses and portable HTML report.
- [ ] Adapter contract and example outside the core; preserve opt-in trust.

Release gate: simulated disconnects, killed clients, stale pending receipts,
invalid artifacts and concurrent requests covered with regression tests.

## v0.3: more creative workflows

- [ ] Practical adapters for Blender rendering and local image generation/TTS,
  prioritized by feedback from real users, not by number of integrations.
- [ ] Bounded parallel builds with explicit CPU/GPU resource limits, failure
  propagation and staging isolation.
- [ ] Optional cache portability and storage deduplication with integrity checks.
- [ ] Version migration rules and stable public extension interface.

## Contribute

Try the ten-shot demo, then report a reproducible problem or a missing operation
from an actual project. Include your platform, tool versions, a minimal manifest
without secrets and expected vs observed behavior. Good initial contribution
areas: platform smoke tests, compatibility fixtures, simple media transforms,
and documentation for a real pipeline. Discuss larger adapters or schema
changes first to avoid duplicated effort.

This roadmap is directional, not a promise of dates. Keep the core small and
prioritize evidence from real workloads over stars or contribution counts.
