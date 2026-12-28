# Architecture and safety boundaries

## Data flow

1. Read a versioned JSON manifest, reject unknown fields, invalid paths,
   duplicate names, missing references, and dependency cycles.
2. Resolve selected targets and their prerequisite nodes in deterministic
   topological order. Compute fingerprints for the declared action, input bytes,
   output names, dependency bytes and executable binary. Each node has a SHA256
   cache key. Dependency *contents*, not their recipe IDs, drive downstream
   invalidation. Identical recipes can share an artifact even across node names.
3. Verify a cached object's receipt and every expected output digest. A hit is
   reusable without executing any action. A miss builds into a fresh stage.
4. Copy inputs and dependency artifacts into the stage and verify their bytes
   against the planned hashes. Execute in a separate working directory. No shell
   interpolation is used. Only successful actions with all declared regular,
   non-symlink, standalone outputs are committed.
5. Flush output files and receipt; rename the complete stage atomically to its
   content-addressed object directory. If an older object is corrupt, move it
   to quarantine. A process crash cannot promote an incomplete stage. Storage
   does not currently offer a power-loss durability guarantee.
6. Persist the last-run report after each node. A single OS-level project lock
   prevents concurrent runs; the lock automatically releases when a process
   dies. Orphaned stages are ignored, not reused or automatically removed.

## Cache layout

```
.shotcache/
  run.lock
  objects/<sha256>/receipt.json
  objects/<sha256>/artifacts/<filename>
  staging/stage-*/...
  quarantine/...
  pending/<node>.json
  last-run.json
```

The object keys include an explicit cache schema version. Metadata records
output bytes and recipe/input/dependency category digests, not prompts, commands,
credential strings or raw execution logs. Never place secrets in the manifest,
declared inputs or generated media. Cached artifacts themselves are ordinary
local files, not encrypted content. The report is a convenience index; the
receipt plus actual bytes decide whether a cache object is reusable.

A workflow JSON, custom-node version, or model format may influence results in
ways not visible from files. For ComfyUI, a user-maintained runtime identifier
must change when the server/model environment changes. For commands, declare
scripts, configuration and all material inputs; executable hashing is not
a substitute for pinning dynamic libraries and runtime/environment state.
Nondeterministic actions get the previous artifact by design until their recipe
or declared inputs change.

## Execution trust

Plans never submit jobs or execute actions (they read local files and locate
executables on PATH). The built-in FFmpeg adapters accept structured local
settings and MP4 dependency artifacts only, not arbitrary FFmpeg switches.
Command actions are disabled by default: `--allow-commands` runs arbitrary trusted
programs, not a sandbox, and programs may access the network or modify arbitrary
files. Only a small environment allowlist is inherited; secrets are never
passed through an automatic credential facility. Don't run untrusted manifests.

ComfyUI execution is also opt-in (`--allow-comfyui`), uses a numeric loopback HTTP
origin (optionally ending in /api) without proxy or redirect handling, and accepts API-format workflow
JSON, not editor export JSON. It submits at most once per execution attempt,
polls job history, and downloads one selected saved output. The local server may
itself execute arbitrary custom nodes, including ones that call paid services.
Use only trusted servers and workflows. Before POST, a pending marker is written
atomically, and updated with the prompt ID if acknowledged. Failed or
interrupted collection blocks automatic resubmission, even after recipe changes.
`--resume-pending NODE` only polls and collects a matching-key acknowledged
prompt; if history is unavailable or the output is invalid the pending marker
remains and no POST is retried. An incomplete download (including truncated
  Content-Length or chunked responses) is never published as a cache artifact. Inspect server queue/history before deliberately
accepting duplicate-execution risk with `--retry-ambiguous NODE`. No automatic
paid-service retry.

The prototype defends against accidental path traversal and cache corruption, not
a malicious local user racing filesystem changes. Arbitrary trusted commands can
access the host directly. The cache directory and its receipts are not a
cryptographic trust boundary against an attacker able to rewrite both.

## Current limits

- Sequential builds and project-local cache; no remote workers, eviction,
  automatic orphan cleanup, shared cache, or generalized publish transaction.
  Explicit quarantine cleanup never deletes committed objects or pending work.
- One latest-run report. No cost estimates presented as measured costs.
- Staging copies file dependencies to avoid accidental mutation of committed
  cache objects, so large videos/model files can require substantial disk space.
- FFmpeg built-ins create solid-color clips, turn still PNG/JPEGs into clips,
  normalize MP4 video to even dimensions/square pixels/selected FPS with black
  padding, and concatenate compatible MP4 clips. Concatenation uses a metadata
  compatibility preflight; ffprobe's binary participates in the cache key.
  This does not prove constant frame pacing of every source frame. No audio by design.
- ComfyUI handles one saved output; no upload, remote hosts, auth, live GPU
  verification. Model-free CPU smoke test confirmed actual server recovery.
  Explicit recovery of acknowledged prompts requires the same
  cache key and surviving server history; a lost acknowledgment cannot be
  recovered safely. The server/model environment pin is declared by the user.
- The published alpha was tested across Linux, Windows and macOS with Python
  3.11–3.13. A fresh full platform matrix is required for the stable candidate.
- Toolchain/driver changes outside the declared recipe and executable bytes may
  affect reproducibility; use explicit versioned inputs/runtime pins.

## Artifact export

`shotcache export NODE:OUTPUT DEST` requires a verified hit for the current
manifest and its dependencies. It locks the cache, copies the artifact with
digest verification into a temporary file in the destination directory, then
publishes the complete copy with an atomic no-overwrite hard link. The
destination must not exist, must be outside the cache and must be on a
filesystem supporting hard links. No action runs or network request is made;
the original artifact is never linked directly to the destination. A process
kill may leave an unreferenced temporary export file, but not a partially
published destination.

## Cache maintenance

`cache-info` reports logical regular-file bytes by group, including per-entry
counts with `--json`. It does not follow links or count multiply linked files.
`prune-quarantine` previews only recognized, safe quarantined object directories;
`--apply` removes those directories under the project lock. It does not evict
old successful recipes, clear pending receipts, or clean staging. This is
intentional: a killed client may have left an expensive child process running.
