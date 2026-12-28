# Mixed-media example

With ShotCache installed and FFmpeg/ffprobe on PATH:

```sh
python examples/mixed-media/demo.py mixed-run
```

This creates a synthetic portrait PNG and a landscape MP4, makes both
compatible 320×180/24fps silent clips, stitches them and exports the result.
First build: all three stages build. Warm build: all three hit cache. Then
the still duration changes from two to three seconds; only the still and
assembly rebuild. `mixed-run/film.mp4` is the final five-second video.
Replace the synthetic inputs with your own files in a different manifest.
For ComfyUI integration, change the still source to a dependency reference
to the saved image node and opt in explicitly. Live GPU generation is not
tested by this example.
