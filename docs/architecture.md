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
settings and declared local media artifacts, not arbitrary FFmpeg switches.
Command actions are disabled by default: `--allow-commands` runs arbitrary trusted
programs, not a sandbox, and programs may access the network or modify arbitrary
files. Only a small environment allowlist is inherited; secrets are never
passed through an automatic credential facility. Don't run untrusted manifests.
Blender frame and local Piper adapters also require `--allow-commands`.
They use explicit trusted scene/voice files and fixed argv, not Python scripts
or shell commands. Blender auto-execution is disabled; scene output nodes
can nevertheless write elsewhere. Piper supports explicitly supplied local
eSpeak voice models/configs. Neither executable is sandboxed.
Remote speech actions use only explicit user-selected fixed Gemini and ElevenLabs
HTTPS endpoints and their respective environment key. A cache miss requires
`--allow-remote-tts`; a cache hit is offline. Per-node receipts written before
POST block automatic paid retries, including after a recipe change. Provider
response bodies/keys are never logged. This is synchronous request handling,
not guaranteed exactly-once billing or provider retention control.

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

- Sequential by default, bounded optional parallel builds and project-local cache; no remote workers, eviction,
  automatic orphan cleanup, shared cache, or generalized publish transaction.
  Explicit quarantine cleanup never deletes committed objects or pending work.
- One latest-run report. No cost estimates presented as measured costs.
- Staging copies file dependencies to avoid accidental mutation of committed
  cache objects, so large videos/model files can require substantial disk space.
- FFmpeg built-ins create solid-color clips, turn still PNG/JPEGs into clips,
  normalize MP4 video to even dimensions/square pixels/selected FPS with black
  padding, and concatenate compatible MP4 clips. Concatenation uses a metadata
  compatibility preflight; ffprobe's binary participates in the cache key.
  This does not prove constant frame pacing of every source frame.
  Picture actions are silent. Separate narration actions join WAV files as mono
  PCM and mux AAC audio to MP4 with an explicit trim/pad-to-picture policy.
- Reusable ComfyUI graph bindings replace only existing literal scalar fields;
  prompt text comes from hashed staged files. Server-side model/reference changes
  still require explicit pins. Inspection lists types without values and no requests.
- Blender supports single-frame PNG output from trusted packed scenes; Piper
  supports explicit local eSpeak ONNX/config and text inputs. They are independently cacheable actions; one expensive action per build is the default. New integrations are CPU-tested, not GPU- or
  all-platform validated.
- ComfyUI handles one saved output; no upload, remote hosts or auth. The model-free CPU and Windows RTX 3060 smoke confirmed actual server recovery; no diffusion model inference was tested.
  Explicit recovery of acknowledged prompts requires the same
  cache key and surviving server history; a lost acknowledgment cannot be
  recovered safely. The server/model environment pin is declared by the user.
- The published alpha was tested across Linux, Windows and macOS with Python
  3.11–3.13. The 0.2.0 Linux/Windows Python 3.11–3.13 matrix passed. macOS 3.13 is
  unverified after runner cancellations; earlier macOS 3.11/3.12 application-code
  checks succeeded on the alpha. The exact 0.2.0 wheel recovered an acknowledged
  model-free ComfyUI prompt on Windows RTX 3060 Laptop GPU (CUDA 12.6),
  reused all three warm artifacts and rebuilt only dependent artifacts after
  a binding edit. Production diffusion workflows remain unvalidated.
- Toolchain/driver changes outside the declared recipe and executable bytes may
  affect reproducibility; use explicit versioned inputs/runtime pins.

## Bounded parallel execution

`run --jobs N` caps concurrent ready nodes (1–32; one by default).
Only the main scheduler writes reports and reserves content keys. Distinct
keys use isolated staging directories; a second node with the same key waits
for the first verified object. Dependency results are published before their
consumers are eligible. FFmpeg CPU-only actions may overlap one expensive
action shared across ComfyUI, Blender, Piper, hosted speech and trusted commands.
This is a conservative per-project concurrency policy, not a GPU-memory,
CPU-core or cross-project reservation system. No additional resource fields
are hashed, so serial/parallel caches are interchangeable.

On failure or interruption, stop dispatching and allow already active actions
to finish or reach their own timeout. The project lock remains held until
workers drain. Successful artifacts stay reusable; unresolved remote receipts
remain available for explicit recovery. This is not a force-cancel guarantee.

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

In v0.2, `retention-plan` takes the project lock,
scans without traversing linked entries, and compares the newest modification
time of each candidate with an explicit age cutoff (30 days by default).
Missing caches remain empty; an existing cache may acquire/create the normal
lock file. Objects must have recognized names, exact receipt/artifact structure
and verified hashes before being labelled for review. Current-manifest and
last-run keys, including keys from partial builds, are retained. Pending receipts
lack historical dependency and stage ownership information, so their presence
blocks all review candidates. Invalid pending metadata, unsafe objects,
missing/malformed or running last-run reports and unresolved manifest keys
also block candidate classification.

The JSON result includes a list of protected keys, blockers, per-entry status
(`keep`, `hold`, `skip`, `review`), last modification and logical bytes.
It is a read-only audit snapshot apart from the project lock, not an eviction
instruction. Other manifests, reactivated recipes, external references and
detached processes are not tracked. The lock coordinates cooperating ShotCache
operations; it does not defend against arbitrary concurrent filesystem writers.
No apply switch exists, and no candidate is removed or relocated.

## Report and pending-job diagnostics

`report --html` renders a UTF-8 self-contained snapshot of the last-run report
with escaped metadata, no scripts, no external assets and a restrictive content
security policy. It is not an artifact integrity check.

`pending` inspects local receipts, including orphaned or invalid receipts, without
network access. `--check-server` explicitly queries only matching acknowledged
ComfyUI jobs via numeric loopback history/queue. It does not query an ambiguous
receipt or a changed/unavailable recipe. The build lock protects receipt
inspection, then is released before remote reads. Running, queued, completed,
failed, unavailable and not-found states describe a read-only snapshot, not a
guarantee that a job is safe to submit again. No marker is cleared or written.


## Packaged media demo

`shotcache demo NEW_DIRECTORY` exercises the actual engine with an
in-package manifest generator. It requires trusted local FFmpeg and ffprobe
on PATH, using only the built-in `ffmpeg.color` and `ffmpeg.concat` actions.
The cold and warm builds use an original manifest; the edited build uses a
second manifest with a single changed color. They share the project cache.
No command-action opt-in, shell invocation, remote calls, model downloads,
external media files or GPU are required.

The parent directory must exist. The demo resolves that parent and acquires
an exclusive new directory with `mkdir`; existing files, directories and
final-component links (even dangling links) are refused. The demo writes
its new manifests and reports exclusively, uses the normal locked/atomic
cache engine, and uses verified export with atomic no-overwrite publication
for the final MP4. Failed or interrupted runs preserve diagnostics and any
completed artifacts instead of cleaning up the destination. The exported
file is independent of cached artifacts and requires the same hard-link
support as ordinary export. As elsewhere, the project trust boundary assumes
no hostile concurrent filesystem writers.

The three per-phase JSON reports and a compact summary describe actual
build counts and elapsed times. The final HTML report only renders the
edited-run snapshot. Generated video and all reports contain synthetic
demo data, not private user inputs or model-performance measurements.

## Declared resource budgets

A node may declare `"resources": {"cpu": 2, "gpu_mib": 3000}` alongside its
action and outputs. Set `shotcache run --jobs 4 --cpu-slots 4 --gpu-mib 6000
--expensive-slots 2` to reserve those declared resources while each worker is
active. Dependencies, duplicate cache keys and safe drain semantics are unchanged.
CPU slots and GPU MiB are scheduling estimates, not enforced OS/driver limits;
measure actual demand before enabling multi-job GPU rendering. By default the
old one-expensive-action policy remains. Multiple expensive slots require an
explicit GPU budget; unknown GPU-capable demand reserves the entire budget
(and a zero budget rejects unknown GPU demand). Impossible requests fail before
any work. Scheduling metadata never affects recipe keys.

## Explicit cache budget and portability

Preview historical-object eviction without deleting anything:

```sh
shotcache cache-evict --max-bytes 10000000000 --older-than-days 30
shotcache cache-evict --max-bytes 10000000000 --protect-manifest alternate.json --apply
```

The budget applies to logical bytes of committed cache objects, not total
disk space. Only age-qualified, complete hash-verified objects outside the
current and last-run recipe keys are eligible. List every other relevant
manifest with `--protect-manifest` (same project root). Pending receipts,
unresolved current keys, unsafe metadata, or an active build block eviction.
Current/report references can prevent reaching the requested budget; the
result reports remaining bytes. Old scratch directories and quarantine are
not evicted. No automatic deletion on builds. Review the dry-run and keep
backups before `--apply`; cached artifacts from unlisted manifests may need
rebuilding.

Transfer complete verified objects using a new directory bundle:

```sh
shotcache cache-pack my-bundle
# Copy the entire my-bundle directory yourself to the other machine.
shotcache cache-unpack my-bundle -f destination/shotcache.json
```

Copy project manifests and source files separately. The bundle contains
cached output bytes and checksums, not input snapshots, pending jobs, secrets
or last-run reports. Existing entries are never overwritten; same-key
different-content conflicts and corrupt bundles are rejected. Transfer only
trusted bundles; hashes detect corruption, not malicious receipt forgery.
Cross-machine hits require matching recipe paths, content, runtime pins and
executable bytes. No automatic remote synchronization is provided.

## Release 0.3.0 validation

The exact 0.3.0 wheel passed all 113 tests locally, the six Linux/Windows Python 3.11–3.13 CI jobs, a real Chromium dashboard smoke, and the Windows RTX 3060 Laptop model-free CUDA smoke described in [production integrations](production-integrations.md#030-validation). The dashboard is read-only and loopback-only. Scheduling claims do not enforce hardware memory limits. macOS remains outside the blocking CI matrix.
