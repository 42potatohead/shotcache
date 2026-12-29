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
