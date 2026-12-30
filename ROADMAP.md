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
- [x] Validate the same workflow on a live GPU; retain CPU and mock tests.
- [x] Publish a tagged pre-release after checking package-name availability,
  install from its packaged wheel in a clean environment and document
  upgrade/uninstall. No registry publication before maintainer approval.

Stable 0.1 release preparation:
- [x] Reject malformed manifests/reports cleanly; reject cache hardlinks and
  Windows reparse points.
- [x] Never commit a truncated ComfyUI artifact; preserve its receipt for resume.
- [x] Cache storage usage and dry-run/explicit quarantine-only cleanup.
- [x] Re-run the installed-wheel Linux/Windows Python 3.11–3.13 matrix with
  FFmpeg available; all six main jobs passed.
- [ ] Complete macOS 3.13 validation (not in the mandatory matrix after runner
  cancellations; prior 3.11/3.12 application-code runs passed).
- [x] Verify a real model-free GPU recovery workflow on Windows RTX 3060.
- [x] Review candidate and publish new immutable 0.1.0 artifacts to GitHub/PyPI.

Stable release gate: the mandatory Linux/Windows matrix passes, clean
installation works, demo rebuild and recovery are reproducible, documentation
states platform limitations, and a live GPU run is recorded and reviewed.
Do not imply GPU validation or publish stable artifacts before that evidence.

## v0.2: production integrations and reliable expensive jobs

0.2.0 was released on GitHub and PyPI; 0.2.0a1 is retained as the historical preview. The current stable version is 0.3.0.

- [x] One-command, offline packaged synthetic media demo with cold/warm
  builds, selective rebuilds, no-overwrite verified export and local reports.

- [x] Explicit collection of a previously acknowledged ComfyUI prompt with
  the same recipe key, without duplicate submission (real CPU server and mock-tested).
- [x] Distinguish queued/running/completed/failed and not-found snapshots for
  matching acknowledged jobs with explicit read-only server queries.
- [x] Validate pending diagnostics against a live GPU server (model-free ComfyUI).
- [x] Explicit cache usage report with byte counts; dry-run, then opt-in
  quarantine-only cleanup under the project lock.
- [x] Advisory retention planning for old successful cache objects and stages,
  with current and reported keys protected and conservative holds on unresolved
  recovery state; no deletion.
- [ ] Design and validate an explicit retention/eviction policy that accounts
  for multiple manifests and protects pending work and active/detached actions.
  Until then historical objects and stages are not automatically removed.
- [x] Human-readable reasons for cache hits/misses and portable HTML report.
- [x] Reusable ComfyUI API workflow bindings, value-free inspection, and selective
  per-shot prompt/seed invalidation.
- [x] Trusted packed-scene Blender frame rendering with independent frame nodes.
- [x] Explicit local Piper models/configuration and per-segment narration, WAV
  assembly and picture-duration narration muxing.
- [x] Optional user-key Gemini/ElevenLabs TTS with paid-network opt-in and
  ambiguous request receipts; validated using fake provider responses only.
- [ ] Live hosted TTS validation using separately authorized API requests.
- [x] Validate installed-wheel Linux/Windows Python 3.11–3.13 tests and the model-free ComfyUI RTX 3060 recovery workflow.
- [ ] Exercise production custom-node GPU workflows and broader native-tool platform coverage.
- [x] Opt-in bounded parallel execution with dependency gating, one expensive-action slot, same-key deduplication and failure/interrupt draining.
- [x] Adapter contract and example outside the core; preserve opt-in trust (0.3).

Release gate: simulated disconnects, killed clients, stale pending receipts,
invalid artifacts and concurrent requests covered with regression tests.

## v0.3: more creative workflows

- [ ] Broader Blender animation ranges/asset staging and additional image/TTS
  backends, prioritized by feedback from real users.
- [x] Declared per-build CPU/GPU scheduling budgets and expensive-action concurrency.
- [ ] Cross-project resource limits and realistic model memory profiling.
- [x] Verified cache pack/unpack and explicit historical-object eviction budgets.
- [ ] Cross-project storage deduplication.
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

## 0.3 stable release

- [x] API workflow importer with explicit text/seed binding.
- [x] External adapter protocol and opt-in executable integration.
- [x] Declared CPU/GPU resource scheduling budgets.
- [x] Read-only interactive local dashboard.
- [x] Explicit historical-object eviction and verified cache directory bundles.
- [x] Cross-platform CI, model-free end-to-end local GPU smoke and review before releasing.
- [x] Publish stable 0.3.0 on GitHub and PyPI.
- [x] Portable Agent Skill, agent-friendly quickstart and docs index.
- [x] npm launcher cross-platform verification and publication; same verified pure-Python wheel.
