# README media

The banner is original vector art created in code. The animation visualizes
the real JSON reports from the bundled synthetic ten-shot FFmpeg example;
it is not a recording of a production GPU workload or a shipped GUI.

Regenerate from the repository directory (Python with Pillow, FFmpeg, and
optionally Inkscape for the PNG rasterization):

```sh
python -m pip install . Pillow
python examples/ten-shots/demo.py demo-run
python tools/render_readme_media.py demo-run
inkscape docs/assets/banner.svg --export-type=png --export-filename=docs/assets/banner.png
ffmpeg -ignore_loop 1 -i docs/assets/demo.gif -vf fps=20,format=yuv420p -c:v libx264 -crf 21 -movflags +faststart -an docs/assets/demo.mp4
```

For a fresh demo, use a directory that does not already exist. Timings may
change across machines; the animation uses the measured results.

Generate the 1280×640 GitHub social preview card after rasterizing the banner:

```sh
python tools/render_social_preview.py
```

Upload `social-preview.png` under the repository's Settings → Social preview.
Committing the image itself does not set the social sharing metadata.
