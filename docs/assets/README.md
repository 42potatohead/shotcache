# README media

The banner and animation are original, code-generated graphics. The animation
shows the three measured reports from the packaged synthetic FFmpeg demo;
it is not a recording of a production GPU workload or a shipped GUI.

Regenerate from the repository directory (Python with Pillow, FFmpeg, and
Inkscape for the PNG rasterization):

```sh
python -m pip install . Pillow
shotcache demo demo-run
python tools/render_readme_media.py demo-run
inkscape docs/assets/banner.svg --export-type=png --export-filename=docs/assets/banner.png
ffmpeg -ignore_loop 1 -i docs/assets/demo.gif -vf fps=20,format=yuv420p -c:v libx264 -crf 21 -movflags +faststart -an docs/assets/demo.mp4
python tools/render_social_preview.py
```

Choose a fresh demo directory. Timings vary across machines; the graphics use
the recorded results, not estimated timings.

Upload the generated 1280×640 `social-preview.png` under repository Settings →
Social preview. Committing the file itself does not set sharing metadata.


## CPU notebook walkthrough

The original 0.3.0 code-animation walkthrough is in
[examples/notebooks](../../examples/notebooks/shotcache-quickstart.ipynb).
The [local HTML preview](quickstart/preview.html) (download and open in a
browser) includes the two original, silent MP4 outputs and measured results.
The [16-second proof](quickstart/cache-proof.mp4) is an editorial comparison
of those outputs; the cold, warm and edited JSON reports are captured from that
one actual run. The small synthetic CPU workload demonstrates cache invalidation,
not diffusion inference or a production speed benchmark.
