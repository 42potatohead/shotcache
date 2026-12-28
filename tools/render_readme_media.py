"""Generate the original README banner and animated visualization of a real demo run.

Requires Pillow, Inkscape only for rasterizing the optional SVG preview.
Run examples/ten-shots/demo.py first; pass its output directory to this script.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs/assets"
BG = "#0a111c"
PANEL = "#111d2b"
BORDER = "#26394a"
TEXT = "#eff8f5"
MUTED = "#9aafb9"
MINT = "#76efd0"
AMBER = "#ffbd79"
ERROR = "#ff8d9e"
BLUE = "#80c8ff"
COLORS = {"HIT": MINT, "BUILT": AMBER, "FAILED": ERROR, "WAIT": "#758999"}
FILM = ["#16354a", "#31536c", "#416f73", "#528985", "#75aa8e", "#c8bd94",
        "#ce996c", "#bf6d52", "#944c47", "#5b3958"]

def svg_banner() -> str:
    parts = ['''<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="480" viewBox="0 0 1280 480" role="img" aria-labelledby="title desc">
<title id="title">ShotCache — Build only the media that changed</title>
<desc id="desc">A dark cinematic illustration of cached green shot nodes and a single orange rebuilt shot, feeding the final video assembly.</desc>
<defs>
  <linearGradient id="bg" x2="1" y2="1"><stop stop-color="#101f30"/><stop offset="1" stop-color="#07101b"/></linearGradient>
  <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="#91b7c9" stroke-opacity=".075"/></pattern>
  <linearGradient id="accent"><stop stop-color="#76efd0"/><stop offset="1" stop-color="#6ab7e7"/></linearGradient>
</defs>
<rect width="1280" height="480" rx="24" fill="url(#bg)"/>
<rect width="1280" height="480" rx="24" fill="url(#grid)"/>
<rect x="19" y="19" width="1242" height="442" rx="19" stroke="#294252" fill="none"/>
<g font-family="Inter,system-ui,Arial,sans-serif">
  <rect x="62" y="56" width="58" height="58" rx="15" fill="#183e41" stroke="#76efd0"/>
  <path d="M76 70h30v30H76z" fill="none" stroke="#76efd0" stroke-width="3" stroke-linejoin="round"/>
  <path d="M81 70v30M101 70v30M76 80h5m-5 10h5m20-10h5m-5 10h5" fill="none" stroke="#76efd0" stroke-width="2"/>
  <path d="M87 86l4 4 7-10" fill="none" stroke="#76efd0" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="136" y="82" font-size="14" font-weight="700" letter-spacing="2.4" fill="#76efd0">LOCAL-FIRST / MEDIA BUILD SYSTEM</text>
  <text x="136" y="104" font-size="13" fill="#9aafb9">OPEN SOURCE · ALPHA PREVIEW</text>
  <text x="56" y="227" font-size="101" font-weight="700" letter-spacing="-7" fill="#eff8f5">Shot<tspan fill="#76efd0">Cache</tspan></text>
  <text x="63" y="280" font-size="31" font-weight="600" fill="#eff8f5">Build only the media that changed.</text>
  <text x="64" y="320" font-size="19" fill="#9aafb9">Incremental renders. Verified artifacts. Resumable workflows.</text>
  <rect x="64" y="363" width="318" height="46" rx="10" fill="#111d2b" stroke="#2a4654"/>
  <text x="80" y="392" font-family="ui-monospace,Consolas,monospace" font-size="17" fill="#76efd0">$ shotcache run</text>
  <circle cx="414" cy="386" r="5" fill="#76efd0"/><text x="427" y="392" font-size="15" fill="#a9c5c9">Reuse what already works.</text>
  <rect x="710" y="61" width="510" height="360" rx="18" fill="#0b1520" stroke="#294252"/>
  <text x="736" y="90" font-size="12" font-weight="700" letter-spacing="2" fill="#9aafb9">INCREMENTAL RENDER</text>
  <circle cx="1188" cy="85" r="5" fill="#76efd0"/>
  <path d="M740 107h450" stroke="#26394a"/>
''']
    for i in range(6):
        x = 736 + (i % 3) * 151
        y = 126 + (i // 3) * 98
        col = AMBER if i == 3 else MINT
        fill = "#382b20" if i == 3 else "#142c2d"
        state = "REBUILD" if i == 3 else "CACHED"
        parts.append(f'<rect x="{x}" y="{y}" width="136" height="80" rx="10" fill="{fill}" stroke="{col}" stroke-opacity=".85"/>')
        parts.append(f'<rect x="{x+10}" y="{y+10}" width="116" height="35" rx="5" fill="{FILM[i]}"/>')
        parts.append(f'<path d="M{x+18} {y+35}l20 -15 18 10 20 -8 22 13" stroke="{col}" fill="none" stroke-width="2" opacity=".75"/>')
        parts.append(f'<text x="{x+10}" y="{y+63}" font-size="11" fill="#eff8f5">SHOT {i+1:02}</text><text x="{x+126}" y="{y+63}" text-anchor="end" font-size="10" font-weight="700" fill="{col}">{state}</text>')
    parts.append('''<path d="M804 304v9h301v-9M955 304v31" stroke="#63878b" fill="none" stroke-width="1.5"/>
  <path d="M955 335l-4-6h8z" fill="#76efd0"/>
  <rect x="838" y="340" width="235" height="54" rx="11" fill="#19302e" stroke="#76efd0"/>
  <path d="M856 354l0 20 17-10z" fill="#76efd0"/>
  <text x="885" y="371" font-size="19" font-weight="700" fill="#eff8f5">Assemble film</text>
  <text x="1190" y="408" text-anchor="end" font-size="11" letter-spacing="1" fill="#9aafb9">ILLUSTRATIVE DAG</text>
</g></svg>''')
    return "".join(parts)

def font(size: int, bold=False, mono=False):
    candidates = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf" if mono else
         f"/usr/share/fonts/truetype/artifacts/inter/Inter_{'700Bold' if bold else '400Regular'}.ttf"),
        ("DejaVuSansMono.ttf" if mono else "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
    ]
    for path in candidates:
        try: return ImageFont.truetype(path, size)
        except OSError: pass
    return ImageFont.load_default(size=size)

PHASES = [
    ("01-cold", "First build", "Build all ten shots and the final assembly.", "$ shotcache run"),
    ("02-warm", "Run it again", "Nothing changed. Every artifact is reused.", "$ shotcache run"),
    ("03-edit-shot04", "Change only shot 04", "Nine stages reuse their verified output.", "edit shot04  /  shotcache run"),
    ("04-failed", "A stage fails", "The completed shot stays cached; the failed gate does not.", "edit shot07  /  gate fails"),
    ("05-resume", "Resume the build", "Reuse ten completed shots; rebuild the gate and assembly.", "fix gate  /  shotcache run"),
]

def draw_frame(report, ix, reveal, tick):
    W,H = 960,540
    im = Image.new("RGB", (W,H), BG); d=ImageDraw.Draw(im)
    def t(x,y,s,size=18,fill=TEXT,bold=False,mono=False): d.text((x,y),s,font=font(size,bold,mono),fill=fill)
    def box(x,y,w,h,fill=PANEL,outline=BORDER,r=12): d.rounded_rectangle((x,y,x+w,y+h),r,fill=fill,outline=outline,width=1)
    # subtle editorial grid and header
    for x in range(0,W,40): d.line((x,0,x,H),fill="#0e1926")
    for y in range(0,H,40): d.line((0,y,W,y),fill="#0e1926")
    box(20,18,920,502,fill="#0d1723",r=18)
    d.rounded_rectangle((40,36,76,72),9,fill="#153b3c",outline=MINT)
    d.rectangle((49,46,67,62),outline=MINT,width=2)
    d.line((52,46,52,62),fill=MINT,width=1);d.line((64,46,64,62),fill=MINT,width=1)
    t(88,39,"ShotCache",23,bold=True)
    t(88,65,"ACTUAL LOCAL FFmpeg DEMO",10,MUTED,bold=True)
    t(774,40,f"{ix+1:02} / 05",20,MINT,bold=True,mono=True)
    t(40,104,PHASES[ix][1],32,bold=True)
    t(40,145,PHASES[ix][2],15,MUTED)
    box(40,181,880,43,fill="#080f18",r=9);t(55,193,PHASES[ix][3],16,MINT,mono=True)
    statuses={n["node"]:n["status"] for n in report["nodes"]}
    now={n["node"]:n["status"] for n in report["nodes"][:reveal]}
    # shot strip + tile statuses. Show actual stage order and only reveal completed rows.
    for i in range(10):
        id=f"shot{i+1:02}"; col=COLORS.get(now.get(id,"WAIT"),COLORS["WAIT"])
        state=now.get(id,"WAIT"); x=40+(i%5)*178;y=244+(i//5)*66
        box(x,y,166,57,fill="#101f29",outline=col,r=8)
        preview=FILM[i]
        if i==3 and ix>=2:preview="#ff8040"
        if i==6 and ix>=3:preview="#44aaff"
        d.rounded_rectangle((x+8,y+8,x+51,y+49),5,fill=preview)
        # filmstrip decoration
        for yy in (y+13,y+22,y+31,y+40):
            d.rectangle((x+11,yy,x+13,yy+3),fill="#0e1722")
            d.rectangle((x+46,yy,x+48,yy+3),fill="#0e1722")
        t(x+60,y+9,f"SHOT {i+1:02}",12,TEXT,bold=True)
        t(x+60,y+29,state,12,col,bold=True,mono=True)
    for label,id,x in [("CHECK / GATE","gate",40),("FINAL ASSEMBLY","assemble",490)]:
        state=now.get(id,"WAIT"); col=COLORS[state]
        box(x,384,430,42,fill="#101f29",outline=col,r=8)
        t(x+12,397,label,13,TEXT,bold=True);t(x+323,397,state,13,col,bold=True,mono=True)
    built=sum(v=="BUILT" for v in now.values());hit=sum(v=="HIT" for v in now.values());failed=sum(v=="FAILED" for v in now.values())
    t(40,449,f"{built:02} built",22,AMBER,bold=True,mono=True);t(270,449,f"{hit:02} reused",22,MINT,bold=True,mono=True);t(528,449,f"{failed:02} failed",22,ERROR if failed else MUTED,bold=True,mono=True)
    elapsed = f"{report['elapsed_seconds']:.3f}s" if reveal>=len(report["nodes"]) else "..."
    t(794,452,elapsed,18,TEXT,bold=True,mono=True)
    for i in range(5):
        d.rounded_rectangle((40+i*27,493,60+i*27,498),2,fill=MINT if i<=ix else "#2a3949")
    t(198,487,"Ten synthetic shots · one safety gate · one assembly · measured local run",12,MUTED)
    return im

def render_demo(demo_dir: Path):
    data=[]
    for file,*_ in PHASES:
        report=json.loads((demo_dir / (file+".json")).read_text())
        data.append({"status":report["status"],"elapsed_seconds":report["elapsed_seconds"],
                     "nodes":[{"node":n["node"],"status":n["status"]} for n in report["nodes"]]})
    (ASSETS/"demo-data.json").write_text(json.dumps(data,indent=2)+"\n")
    frames=[]; delays=[]
    for ix,report in enumerate(data):
        n=len(report["nodes"])
        for k in range(1,n+1,2):
            frames.append(draw_frame(report,ix,k,0));delays.append(85)
        frames.append(draw_frame(report,ix,n,0));delays.append(1800 if ix!=4 else 2500)
    frames[0].save(ASSETS/"demo.gif",save_all=True,append_images=frames[1:],duration=delays,loop=0,optimize=True)
    draw_frame(data[2],2,len(data[2]["nodes"]),0).save(ASSETS/"demo-still.png")
    print("Rendered",len(frames),"frames; duration",sum(delays)/1000,"s")

def main():
    p=argparse.ArgumentParser();p.add_argument("demo_dir",type=Path);args=p.parse_args()
    ASSETS.mkdir(parents=True,exist_ok=True)
    (ASSETS/"banner.svg").write_text(svg_banner())
    render_demo(args.demo_dir)

if __name__=="__main__": main()
