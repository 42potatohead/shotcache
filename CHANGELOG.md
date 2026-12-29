# Changelog

## 0.3 development (unreleased)

- Scaffold trusted ComfyUI API exports as independently cached shot nodes.
- Run external adapters via a versioned JSON staging contract and explicit opt-in.
- Declare CPU slots, GPU MiB and expensive action concurrency limits.
- Inspect live local dependency/status snapshots with a read-only dashboard.
- Preview/apply conservative historical-object budgets and transfer verified cache objects.

## 0.2.0

- Opt-in bounded parallel execution (`run --jobs N`) with dependency gating,
  one shared expensive-action slot, same-key deduplication, deterministic
  reports and safe draining of already running actions after failure or
  interruption. Default sequential behaviour and cache keys are unchanged.
- Extend real-server smoke test to inspect an acknowledged job, recover it,
  verify independent media caching, and selectively rebuild after a workflow
  binding edit. Model-free validation only; no diffusion-model claim.
- Correct pending receipt text to include remote TTS receipts.

## 0.2.0a1 (alpha preview)

- Optional bring-your-own-key Gemini and ElevenLabs narration via `tts.remote`.
  Hash-verified offline cache hits; explicit paid-network opt-in on misses;
  secret-free pending receipts block automatic resubmission after uncertainty.
  Provider HTTP behavior mock-tested; live requests remain unvalidated.

- Reuse one ComfyUI API workflow across shot nodes with typed literal and text-file
  bindings; inspect bindable fields without exposing their values or contacting a server.
- Add trusted packed-scene Blender single-frame PNG rendering and local Piper
  TTS WAV synthesis from explicit text, model and configuration inputs.
- Add WAV narration concatenation/resampling and explicit picture-duration
  MP4 narration muxing independent of picture rendering.

- Add an installed-wheel `demo NEW_DIRECTORY` command with real built-in
  FFmpeg cold, warm and edited-shot builds, no-overwrite export, HTML final
  report and JSON phase summaries. No model downloads, commands opt-in or
  remote requests are required.

- Add read-only pending-job diagnostics with opt-in history/queue queries.
- Export a portable, locally rendered HTML last-run report.
- Add advisory-only `retention-plan` for old, verified historical objects and
  staging directories. Protect current recipe and last-run references; hold
  all candidates on pending work, unresolved keys or malformed recovery state.
  No eviction, remote requests or action execution.

## 0.1.0 (stable)

- Reject incomplete ComfyUI transfers without committing a partial artifact.
  Resume an acknowledged job without issuing a second submission.
- Reject non-finite JSON numbers, invalid Unicode, malformed action types and
  invalid report rows with user-facing errors.
- Reject Windows reparse points and hardlinked cached artifacts.
- Add cache-info (logical byte inventory) and dry-run quarantine pruning, with
  explicit --apply and project locking. Committed outputs and pending work are
  never removed.
- Clarify installation, recovery and maintenance documentation.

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
