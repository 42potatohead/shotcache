# Handing off an animation cache to another checkout

A collaborator should not have to render the same shots just to preview a film
or change a single scene. ShotCache 0.3.0 can export verified cache objects,
then import them into a separate copy of the source project.

This walkthrough was tested with the published 0.3.0 wheel, Python 3.12 and
FFmpeg 7.1 on Linux. It uses the same local Python/FFmpeg toolchain in two
separate directories, not two physical computers. No AI models, GPU, hosted
API or special services are required.

## 1. Render and pack

Run these commands from the source repository. Use fresh directory names.

```sh
python -m pip install shotcache==0.3.0
python examples/code-animation/init.py animation-source
shotcache run -f animation-source/shotcache.json --allow-commands --json
shotcache export -f animation-source/shotcache.json film:video source-film.mp4
shotcache cache-pack -f animation-source/shotcache.json animation-bundle
```

The starter renders three short animations with a Python renderer and FFmpeg,
then assembles them. The pack contains the four verified result objects.

## 2. Transfer both source and verified cached results

The source project and the cache pack are separate. On a POSIX shell on the
same machine, simulate the handoff by copying the source files into a fresh
directory (not the hidden cache directory):

```sh
mkdir animation-receiver
cp animation-source/*.json animation-source/render_shot.py animation-receiver/
shotcache cache-unpack -f animation-receiver/shotcache.json animation-bundle
shotcache run -f animation-receiver/shotcache.json --allow-commands --json
shotcache export -f animation-receiver/shotcache.json film:video receiver-film.mp4
sha256sum source-film.mp4 receiver-film.mp4
```

For an actual transfer, send the entire bundle directory and the source
files via your usual trusted file sharing or source control. Copy other
declared inputs in a real project, too. Keep secrets out of manifests and
cached media; inspect the files intended for sharing.

A compatible execution environment is essential to reuse. Runtime, executable
and input identities must still match. This starter pins Python and FFmpeg;
when the receiver uses a different interpreter path, update the command
path and refresh the runtime input using the documented scaffold options.
Changed paths/toolchains may invalidate the relevant results. The test here
did not validate cross-operating-system reuse.

## 3. Edit one scene

Change only the color in `animation-receiver/orbit02.json`, then run:

```sh
shotcache run -f animation-receiver/shotcache.json --allow-commands --json
```

In the measured test, ShotCache built orbit02 and the film while reusing
orbit01 and orbit03. Re-export the film to a new filename to inspect it.

| Stage | Source | Receiver | Receiver after edit |
|---|---|---|---|
| orbit01 | BUILT | HIT | HIT |
| orbit02 | BUILT | HIT | BUILT |
| orbit03 | BUILT | HIT | HIT |
| film | BUILT | HIT | BUILT |

The two unedited exported MP4 files were byte-for-byte identical; FFprobe
reported 72 frames, 320×180 at 12 fps, six seconds. Re-importing the unchanged
bundle reused all four already-present objects without overwriting them.
Appending bytes to a copied bundle's artifact caused import to reject the
bundle with exit code 2 and no imported object files. No production performance
or cross-device benchmark is implied.

## Safety and limits

- Transfer only trusted project files and bundles. Hashes detect corruption,
  not maliciously forged metadata; the format is not a signed attestation.
- `--allow-commands` permits the trusted manifest's local commands and is
  required for the starter even if all nodes will hit the cache. It is not a
  sandbox. Inspect scripts and manifests before enabling it.
- A cache bundle does not include input snapshots, pending remote receipts or
  last-run reports. Avoid putting sensitive outputs in any bundle you share.
- This is an explicit transfer, not automatic synchronization or a remote
  execution service. Keep separate copies of important exported deliverables.

See [cache portability](architecture.md#explicit-cache-budget-and-portability)
and the [existing-pipeline adoption guide](adopting-existing-pipeline.md).
