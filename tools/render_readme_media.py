"""Render restrained README artwork from the packaged ShotCache demo reports.

Run "shotcache demo NEW_DIRECTORY" first, then pass that directory here.
Pillow is only needed to regenerate the documentation assets.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs/assets"
PAPER = "#f7f5ef"
INK = "#202422"
MUTED = "#626965"
RULE = "#d3d7d0"
REUSED = "#dce7df"
REUSE_INK = "#28533a"
BUILT = "#b84f2e"
WHITE = "#ffffff"


def font(size, bold=False, mono=False):
    name = "DejaVuSansMono" if mono else "DejaVuSans"
    return ImageFont.truetype(f"{name}{'-Bold' if bold else ''}.ttf", size)


def label(draw, xy, value, size=22, fill=INK, bold=False, mono=False):
    draw.text(xy, value, font=font(size, bold, mono), fill=fill, anchor="lt")


def svg_banner():
    return """<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="400" viewBox="0 0 1280 400" role="img" aria-labelledby="title desc">
<title id="title">ShotCache</title><desc id="desc">Incremental builds for creative media pipelines.</desc>
<rect width="1280" height="400" fill="#f7f5ef"/>
<path d="M60 61H1220M60 339H1220" stroke="#d3d7d0" stroke-width="2"/>
<g font-family="DejaVu Sans, sans-serif" fill="#202422">
<text x="64" y="103" font-family="DejaVu Sans Mono, monospace" font-size="17">LOCAL-FIRST / OPEN SOURCE</text>
<text x="60" y="221" font-size="98" font-weight="700" letter-spacing="-5">ShotCache</text>
<text x="64" y="277" font-size="29">Incremental builds for creative media.</text>
<text x="64" y="372" font-family="DejaVu Sans Mono, monospace" font-size="15" fill="#626965">ComfyUI / Blender / FFmpeg / TTS</text>
<text x="1217" y="372" text-anchor="end" font-family="DejaVu Sans Mono, monospace" font-size="15" fill="#626965">v0.2</text>
</g>
<g transform="translate(902 114)">
<rect width="88" height="88" fill="#dce7df" stroke="#28533a" stroke-width="2"/>
<rect x="103" width="88" height="88" fill="#b84f2e"/>
<rect x="206" width="88" height="88" fill="#dce7df" stroke="#28533a" stroke-width="2"/>
<path d="M44 88V118H250V88M147 88V118V145" stroke="#626965" fill="none" stroke-width="3"/>
<rect x="103" y="145" width="88" height="40" fill="#202422"/>
<g font-family="DejaVu Sans Mono, monospace" font-size="15" text-anchor="middle">
<text x="44" y="50" fill="#28533a">HIT</text><text x="147" y="50" fill="#fff">BUILD</text><text x="250" y="50" fill="#28533a">HIT</text><text x="147" y="171" fill="#fff">OUT</text>
</g></g></svg>"""


def stage_data(directory):
    summary = json.loads((directory / "demo-summary.json").read_text())
    if summary["status"] != "success":
        raise ValueError("Demo must finish successfully")
    result = []
    for phase in summary["rounds"]:
        report = json.loads((directory / phase["report"]).read_text())
        nodes = [{"node": n["node"], "status": n["status"]} for n in report["nodes"]]
        if sum(n["status"] == "BUILT" for n in nodes) != phase["built"] or sum(n["status"] == "HIT" for n in nodes) != phase["hit"]:
            raise ValueError("Summary and report disagree")
        result.append({"phase": phase["phase"], "elapsed_seconds": phase["elapsed_seconds"], "nodes": nodes})
    return result


def draw_frame(report, index):
    canvas = Image.new("RGB", (1120, 620), PAPER)
    d = ImageDraw.Draw(canvas)
    titles = ["First build", "No changes", "Edit shot 04"]
    comments = ["All artifacts are built.", "All artifacts are reused.", "Only the edited shot and assembly rebuild."]
    label(d, (54, 35), "ShotCache  /  v0.2", 22, bold=True)
    label(d, (912, 40), f"0{index+1} / 03", 19, MUTED, mono=True)
    d.line((54, 76, 1066, 76), fill=RULE, width=2)
    label(d, (54, 107), titles[index], 51, bold=True)
    label(d, (56, 177), comments[index], 22, MUTED)
    statuses = dict((n["node"], n["status"]) for n in report["nodes"])
    label(d, (56, 236), "SHOT ARTIFACTS", 16, MUTED, mono=True)
    for i in range(10):
        state = statuses[f"shot{i+1:02}"]
        x = 56 + 101*i
        hit = state == "HIT"
        d.rectangle((x, 274, x+89, 364), fill=REUSED if hit else BUILT)
        label(d, (x+9, 285), f"{i+1:02}", 18, REUSE_INK if hit else WHITE, mono=True)
        label(d, (x+9, 335), state, 13, REUSE_INK if hit else WHITE, bold=True, mono=True)
    d.line((56, 390, 1054, 390), fill=RULE, width=2)
    label(d, (56, 419), "assemble", 21, mono=True)
    s = statuses["assemble"]
    label(d, (260, 420), s, 20, REUSE_INK if s == "HIT" else BUILT, bold=True, mono=True)
    built = sum(s == "BUILT" for s in statuses.values())
    reused = sum(s == "HIT" for s in statuses.values())
    label(d, (56, 475), f"{built:02} built", 39, BUILT, bold=True, mono=True)
    label(d, (350, 475), f"{reused:02} reused", 39, REUSE_INK, bold=True, mono=True)
    label(d, (840, 485), f"{report['elapsed_seconds']:.2f}s", 29, INK, mono=True)
    d.line((54, 540, 1066, 540), fill=RULE, width=2)
    label(d, (56, 562), "Actual local synthetic FFmpeg run · not a GPU benchmark", 17, MUTED)
    return canvas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("demo_dir", type=Path)
    args = parser.parse_args()
    ASSETS.mkdir(parents=True, exist_ok=True)
    reports = stage_data(args.demo_dir)
    if [r["phase"] for r in reports] != ["cold", "warm", "edited"]:
        raise ValueError("Expected cold/warm/edited phases")
    (ASSETS / "banner.svg").write_text(svg_banner(), encoding="utf-8")
    (ASSETS / "demo-data.json").write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    frames = [draw_frame(report, ix) for ix, report in enumerate(reports)]
    frames[0].save(ASSETS / "demo.gif", save_all=True, append_images=frames[1:],
                   duration=[2500, 2500, 4000], loop=0, optimize=True)
    frames[-1].save(ASSETS / "demo-still.png", optimize=True)


if __name__ == "__main__":
    main()
