# Real ComfyUI recovery smoke test

Run a trusted local ComfyUI server with default built-in nodes, no external
custom nodes or model downloads. Use an isolated server/output directory where
possible. The test creates one tiny synthetic solid-color image, resizes and
saves it. It deliberately terminates the ShotCache client after ComfyUI
acknowledges its prompt, then resumes collection with the real CLI and converts
the recovered image into a one-second silent MP4 via FFmpeg.

From the repository with Python 3.11+, ShotCache and FFmpeg/ffprobe installed:

```sh
python examples/comfyui-recovery/smoke.py smoke-run --endpoint http://127.0.0.1:8188/api
```

For a GPU-specific smoke test, run ComfyUI with `--gpu-only --listen 127.0.0.1`
(on an available CUDA/MPS/XPU device) and add `--require-gpu` to the command.
The script refuses to label a CPU or default-intermediate run as a GPU smoke
test. It validates a model-free image graph; it does not claim any diffusion
model compatibility, performance or expensive inference benchmark.

Modern ComfyUI supports the /api prefix; on older servers, omit /api.
Use a new output directory for each attempt. The saved synthetic image also
remains in the ComfyUI server's output directory under a uniquely prefixed
filename. `smoke-result.json` contains device/configuration and result summary;
no credentials or private project inputs are necessary.
